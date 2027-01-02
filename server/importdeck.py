"""Add a shared deck (.apkg) to an account from a link or an upload."""

from __future__ import annotations

import ipaddress
import logging
import shutil
import socket
import threading
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterable, Callable, Iterable
from urllib.parse import urljoin, urlsplit

import httpx
from anki.collection import Collection, ImportAnkiPackageOptions, ImportAnkiPackageRequest
from anki.utils import ids2str

from .profiles import ProfileStore
from .settings import Settings
from .sync import _stop_media, sync

log = logging.getLogger("anki_dashboard")

CHUNK = 1 << 16
MAX_REDIRECTS = 5
TIMEOUT = httpx.Timeout(30.0)


class DeckImportError(Exception):
    """A problem shown to the user as is."""


def too_big(limit: int) -> DeckImportError:
    return DeckImportError(f"That file is over {limit // 2**20} MB.")


def not_allowed() -> DeckImportError:
    return DeckImportError("That link isn't allowed.")


def is_public(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:  # e.g. an IPv6 address with a zone, fe80::1%en0
        return False
    return a.is_global and not a.is_multicast


def check_url(url: str) -> str:
    """The URL, stripped, if it is http(s) and every address it resolves to is
    public; so a signed-in account cannot make the server fetch internal hosts."""
    url = url.strip()
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError as e:
        raise not_allowed() from e
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise not_allowed()
    try:
        infos = socket.getaddrinfo(parts.hostname, port or (443 if parts.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as e:
        raise DeckImportError(f"Couldn't download: can't find {parts.hostname}.") from e
    if not infos or not all(is_public(info[4][0]) for info in infos):
        raise not_allowed()
    return url


def _save(chunks: Iterable[bytes], dest: Path, limit: int, total: int | None,
          progress: Callable[[int, int | None], None]) -> None:
    done = 0
    with open(dest, "wb") as f:
        for chunk in chunks:
            done += len(chunk)
            if done > limit:
                raise too_big(limit)
            f.write(chunk)
            progress(done, total)


def download(url: str, dest: Path, limit: int, progress: Callable[[int, int | None], None]) -> None:
    """Stream url into dest, checking every redirect hop."""
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            url = check_url(url)
            try:
                with client.stream("GET", url) as r:
                    if r.has_redirect_location:
                        url = urljoin(url, r.headers["location"])
                        continue
                    if r.status_code != 200:
                        raise DeckImportError(f"Couldn't download: the server answered {r.status_code}.")
                    length = r.headers.get("content-length", "")
                    total = int(length) if length.isdigit() else None
                    if total is not None and total > limit:
                        raise too_big(limit)
                    _save(r.iter_bytes(CHUNK), dest, limit, total, progress)
                    return
            except httpx.HTTPError as e:
                raise DeckImportError(f"Couldn't download: {e or type(e).__name__}.") from e
    raise DeckImportError("Couldn't download: too many redirects.")


async def receive(chunks: AsyncIterable[bytes], dest: Path, limit: int) -> None:
    """Write an uploaded body to dest as it arrives."""
    done = 0
    with open(dest, "wb") as f:
        async for chunk in chunks:
            done += len(chunk)
            if done > limit:
                raise too_big(limit)
            f.write(chunk)


COLLECTIONS = {"collection.anki21b", "collection.anki21", "collection.anki2"}


def not_deck() -> DeckImportError:
    return DeckImportError("That isn't an Anki deck (.apkg).")


def validate(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
    except (zipfile.BadZipFile, OSError) as e:
        raise not_deck() from e
    if not names & COLLECTIONS:
        raise not_deck()


@dataclass
class Imported:
    decks: list[str]  # top-level decks the import touched
    cards: int

    def message(self, later: bool = False) -> str:
        what = ", ".join(self.decks)
        n = f"{self.cards:,} card{'' if self.cards == 1 else 's'}"
        return f"Added {what} ({n})" + ("; it will sync later." if later else ".")


def import_apkg(col: Collection, path: Path) -> Imported:
    try:
        resp = col.import_anki_package(ImportAnkiPackageRequest(
            package_path=str(path),
            options=ImportAnkiPackageOptions(with_scheduling=False, with_deck_configs=True)))
    except Exception as e:
        log.exception("deck import failed")
        raise DeckImportError(f"Import failed: {e}") from e
    ilog = resp.log
    nids = [n.id.nid for n in (*ilog.new, *ilog.updated, *ilog.duplicate)]
    if not nids:
        raise DeckImportError("That deck has no cards.")
    decks: list[str] = []
    cards = 0
    for did, count in col.db.all(f"select did, count() from cards where nid in {ids2str(nids)} group by did"):
        top = col.decks.name(did).split("::")[0]
        if top not in decks:
            decks.append(top)
        cards += count
    return Imported(sorted(decks), cards)


def temp_path(settings: Settings, user: str) -> Path:
    d = settings.data / "imports" / user
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{uuid.uuid4().hex}.apkg"


def clear_temp(settings: Settings) -> None:
    """Leftovers from a crash or restart mid-import."""
    shutil.rmtree(settings.data / "imports", ignore_errors=True)


class Busy(Exception):
    def __init__(self):
        super().__init__("An import is already running.")


@dataclass
class Job:
    stage: str = "starting"
    done: int = 0
    total: int | None = None
    message: str = ""

    @property
    def finished(self) -> bool:
        return self.stage in ("done", "error")

    def as_dict(self) -> dict:
        return {"stage": self.stage, "done": self.done, "total": self.total,
                "message": self.message, "finished": self.finished}


class Jobs:
    """The latest import of each user, run in a background thread."""

    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def get(self, user: str) -> Job | None:
        return self._jobs.get(user)

    def running(self, user: str) -> bool:
        job = self._jobs.get(user)
        return job is not None and not job.finished

    def start(self, user: str, work: Callable[[Job], str]) -> Job:
        with self._lock:
            if self.running(user):
                raise Busy()
            job = self._jobs[user] = Job()
        threading.Thread(target=self._run, args=(user, job, work), daemon=True).start()
        return job

    @staticmethod
    def _run(user: str, job: Job, work: Callable[[Job], str]) -> None:
        try:
            job.message = work(job)
            job.stage = "done"
        except DeckImportError as e:
            job.message = str(e)
            job.stage = "error"
        except Exception:
            log.exception("deck import failed for %s", user)
            job.message = "Import failed."
            job.stage = "error"


def add_deck(store: ProfileStore, settings: Settings, user: str, job: Job, path: Path,
             url: str | None = None) -> str:
    """Download (for a link), validate, import and sync; path is always removed."""
    try:
        if url:
            job.stage = "downloading"

            def progress(done: int, total: int | None) -> None:
                job.done, job.total = done, total
            download(url, path, settings.import_max_bytes, progress)
        validate(path)
        job.stage = "importing"
        with store.open_col(user) as col:
            added = import_apkg(col, path)
            # Anki scans the media folder only when a media sync starts, so end any
            # running one and let sync() start a fresh one that sees the new files.
            _stop_media(col)
    finally:
        path.unlink(missing_ok=True)
    job.stage = "syncing"
    try:
        status = sync(store, settings, user)  # also starts uploading the deck's media
    except Exception:
        log.exception("sync after deck import failed for %s", user)
        return added.message(later=True)
    return added.message(later=status == "deferred")
