"""Per-profile storage: encrypted sync key and a long-lived Anki collection."""

from __future__ import annotations

import json
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from anki.collection import Collection
from anki.sync import SyncAuth
from cryptography.fernet import Fernet

from .settings import Settings

NAME_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
REVIEW_LEASE_SECONDS = 180


class ProfileStore:
    def __init__(self, settings: Settings):
        self.root = settings.data / "profiles"
        self.endpoint = settings.sync_endpoint
        self.fernet = Fernet(settings.secret_key.encode())
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._cols: dict[str, Collection] = {}
        self._review_leases: dict[str, dict[str, float]] = {}
        self._ended_reviews: dict[str, dict[str, float]] = {}

    def _dir(self, user: str) -> Path:
        if not NAME_RE.match(user) or user in (".", ".."):
            raise ValueError(f"bad username: {user!r}")
        d = self.root / user
        d.mkdir(parents=True, exist_ok=True)
        return d

    def col_path(self, user: str) -> Path:
        return self._dir(user) / "collection.anki2"

    def exists(self, user: str) -> bool:
        return NAME_RE.match(user) is not None and (self.root / user / "auth").exists()

    def save_auth(self, user: str, hkey: str, endpoint: str) -> None:
        blob = json.dumps({"hkey": hkey, "endpoint": endpoint}).encode()
        p = self._dir(user) / "auth"
        p.write_bytes(self.fernet.encrypt(blob))
        p.chmod(0o600)

    def auth(self, user: str) -> SyncAuth:
        d = json.loads(self.fernet.decrypt((self._dir(user) / "auth").read_bytes()))
        # The configured server, not the stored address: the built-in one's port changes, and people move servers.
        return SyncAuth(hkey=d["hkey"], endpoint=self.endpoint)

    def last_synced(self, user: str) -> int | None:
        try:
            return int((self._dir(user) / "last-sync").read_text(encoding="ascii"))
        except (OSError, ValueError):
            return None

    def record_sync(self, user: str, timestamp: int) -> None:
        path = self._dir(user) / "last-sync"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(str(timestamp), encoding="ascii")
        temporary.replace(path)

    def _lock(self, user: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(user, threading.Lock())

    def review_heartbeat(self, user: str, review_id: str) -> None:
        """Keep syncs in other tabs from clearing this tab's review undo history."""
        with self._guard:
            ended = self._ended_reviews.get(user)
            now = time.monotonic()
            if ended and ended.get(review_id, 0) > now:
                return
            if ended:
                ended.pop(review_id, None)
                if not ended:
                    self._ended_reviews.pop(user, None)
            leases = self._review_leases.setdefault(user, {})
            leases[review_id] = now + REVIEW_LEASE_SECONDS

    def review_end(self, user: str, review_id: str) -> None:
        with self._guard:
            self._ended_reviews.setdefault(user, {})[review_id] = time.monotonic() + REVIEW_LEASE_SECONDS
            leases = self._review_leases.get(user)
            if leases is None:
                return
            leases.pop(review_id, None)
            if not leases:
                self._review_leases.pop(user, None)

    def review_active(self, user: str, except_id: str | None = None) -> bool:
        now = time.monotonic()
        with self._guard:
            leases = self._review_leases.get(user)
            ended = self._ended_reviews.get(user)
            if ended is not None:
                for review_id, until in list(ended.items()):
                    if until <= now:
                        del ended[review_id]
                if not ended:
                    self._ended_reviews.pop(user, None)
            if leases is None:
                return False
            for review_id, until in list(leases.items()):
                if until <= now:
                    del leases[review_id]
            if not leases:
                self._review_leases.pop(user, None)
                return False
            return any(review_id != except_id for review_id in leases)

    def media_dir(self, user: str) -> Path:
        return self._dir(user) / "collection.media"

    @contextmanager
    def open_col(self, user: str):
        """The profile's collection, kept open so background media sync can
        run. Callers hold the profile lock while they use it."""
        path = self.col_path(user)
        with self._lock(user):
            col = self._cols.get(user)
            if col is None or col.db is None:
                col = self._cols[user] = Collection(str(path))
            yield col

    @contextmanager
    def login_col(self, user: str):
        """A collection to sign in with: the open one if a page holds it
        (a second handle on the same file fails), else a throwaway one, so
        failed sign-ins for unknown names don't keep collections open."""
        with self._lock(user):
            col = self._cols.get(user)
            if col is not None and col.db is not None:
                yield col
                return
        col = Collection(str(self.col_path(user)))
        try:
            yield col
        finally:
            col.close()

    def close_all(self) -> None:
        for user in list(self._cols):
            with self._lock(user):
                col = self._cols.pop(user, None)
                if col is not None and col.db is not None:
                    col.abort_media_sync()
                    col.close()
