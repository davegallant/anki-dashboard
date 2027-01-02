"""Sync a profile's collection with the Anki sync server."""

from __future__ import annotations

import logging
import time

from anki.collection import Collection

from .profiles import ProfileStore
from .settings import Settings

NO_CHANGES, NORMAL_SYNC, FULL_SYNC, FULL_DOWNLOAD, FULL_UPLOAD = 0, 1, 2, 3, 4
log = logging.getLogger(__name__)


class SyncConflict(Exception):
    """The server needs a full sync but this copy has unsynced reviews or note edits."""


def login(store: ProfileStore, settings: Settings, user: str, password: str) -> None:
    with store.login_col(user) as col:
        auth = col.sync_login(user, password, settings.sync_endpoint)
    store.save_auth(user, auth.hkey, auth.endpoint or settings.sync_endpoint)


def _start_media(col: Collection, auth) -> None:
    """Media syncs in the background inside Anki's backend; the collection
    stays open (ProfileStore keeps it) and usable meanwhile."""
    if not col.media_sync_status().active:
        col.sync_media(auth)


def _stop_media(col: Collection, timeout: float = 30) -> None:
    if col.media_sync_status().active:
        col.abort_media_sync()
        deadline = time.time() + timeout
        while col.media_sync_status().active and time.time() < deadline:
            time.sleep(0.1)


def _full(col: Collection, auth, upload: bool) -> None:
    _stop_media(col)
    col.close_for_full_sync()
    col.full_upload_or_download(auth=auth, server_usn=None, upload=upload)
    col.reopen(after_full_sync=True)


def _unsynced_work(col: Collection) -> bool:
    """Reviews or note edits that a full download would lose. Changed cards don't
    count: Anki also changes those by itself, such as unburying them each day."""
    return any(col.db.scalar(f"select 1 from {table} where usn = -1 limit 1") for table in ("revlog", "notes"))


def sync(store: ProfileStore, settings: Settings, user: str, review_id: str | None = None) -> str:
    """Sync the collection, then start a background media sync."""
    auth = store.auth(user)
    with store.open_col(user) as col:
        if store.review_active(user, except_id=review_id):
            return "deferred"
        result = _sync_collection(col, auth, settings, user)
        try:
            store.record_sync(user, int(time.time() * 1000))
        except OSError:
            log.exception("could not record the last collection sync for %s", user)
        try:
            _start_media(col, auth)
        except Exception:
            log.exception("could not start media sync for %s", user)
        return result


def _sync_collection(col: Collection, auth, settings: Settings, user: str) -> str:
    req = col.sync_collection(auth, False).required
    if req == NO_CHANGES:
        return "none"
    if req == NORMAL_SYNC:
        return "normal"
    if req == FULL_UPLOAD:
        _full(col, auth, upload=True)
        return "uploaded"
    if req == FULL_DOWNLOAD or (req == FULL_SYNC and not _unsynced_work(col)):
        _full(col, auth, upload=False)
        return "downloaded"
    raise SyncConflict(user)
