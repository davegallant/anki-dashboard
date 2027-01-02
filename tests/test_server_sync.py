# tests/test_server_sync.py
import pytest
from anki.collection import Collection
from anki.scheduler.v3 import CardAnswer

from server.profiles import ProfileStore
from server.sync import SyncConflict, login, sync


def _other_device(settings, tmp_path, deck="Spanish"):
    """A plain Anki client that adds a deck with one card and uploads it."""
    other = Collection(str(tmp_path / "other.anki2"))
    n = other.new_note(other.models.by_name("Basic"))
    n["Front"], n["Back"] = "hola", "hello"
    other.add_note(n, other.decks.id(deck))
    auth = other.sync_login("dev", "pw", settings.sync_endpoint)
    other.sync_collection(auth, False)
    other.close_for_full_sync()
    other.full_upload_or_download(auth=auth, server_usn=None, upload=True)
    other.close()


def test_bad_password(settings):
    with pytest.raises(Exception):
        login(ProfileStore(settings), settings, "dev", "nope")


def test_new_account_gets_nothing_added(settings):
    store = ProfileStore(settings)
    login(store, settings, "dev", "pw")
    assert store.last_synced("dev") is None
    sync(store, settings, "dev")
    first_sync = store.last_synced("dev")
    assert isinstance(first_sync, int)
    with store.open_col("dev") as col:
        assert col.note_count() == 0
    assert sync(store, settings, "dev") == "none"
    assert store.last_synced("dev") >= first_sync


@pytest.mark.parametrize("operation", ["record_sync", "media_sync_status"])
def test_collection_sync_still_succeeds_after_a_followup_failure(settings, monkeypatch, operation):
    store = ProfileStore(settings)
    login(store, settings, "dev", "pw")

    def unavailable(*args):
        raise OSError("unavailable")

    monkeypatch.setattr(store if operation == "record_sync" else Collection, operation, unavailable)
    try:
        assert sync(store, settings, "dev") == "none"
    finally:
        store.close_all()


def test_existing_account_downloads(settings, tmp_path):
    _other_device(settings, tmp_path)
    store = ProfileStore(settings)
    login(store, settings, "dev", "pw")
    assert sync(store, settings, "dev") == "downloaded"
    with store.open_col("dev") as col:
        assert col.decks.id_for_name("Spanish") and col.note_count() == 1
    assert sync(store, settings, "dev") == "none"


def test_full_sync_with_local_changes_is_a_conflict(settings, tmp_path):
    _other_device(settings, tmp_path)
    store = ProfileStore(settings)
    login(store, settings, "dev", "pw")
    sync(store, settings, "dev")
    last_sync = store.last_synced("dev")
    with store.open_col("dev") as col:
        col.mod_schema(check=False)  # forces the next sync to need a full sync
        col.decks.select(col.decks.id_for_name("Spanish"))
        card = col.sched.getCard()
        states = col._backend.get_scheduling_states(card.id)
        col.sched.answer_card(col.sched.build_answer(card=card, states=states, rating=CardAnswer.GOOD))
    with pytest.raises(SyncConflict):
        sync(store, settings, "dev")
    assert store.last_synced("dev") == last_sync


def test_full_sync_keeps_unsynced_note_edits(settings, tmp_path):
    _other_device(settings, tmp_path)
    store = ProfileStore(settings)
    login(store, settings, "dev", "pw")
    sync(store, settings, "dev")
    with store.open_col("dev") as col:
        col.mod_schema(check=False)  # forces the next sync to need a full sync
        note = col.get_note(col.find_notes("")[0])
        note["Back"] = "edited here"
        col.update_note(note)
    with pytest.raises(SyncConflict):
        sync(store, settings, "dev")
    with store.open_col("dev") as col:
        assert col.get_note(col.find_notes("")[0])["Back"] == "edited here"


def test_media_downloads_after_sync(settings, tmp_path):
    import time
    store = ProfileStore(settings)
    login(store, settings, "dev", "pw")
    sync(store, settings, "dev")
    # Another device adds a sound file and syncs it up.
    other = Collection(str(tmp_path / "dev.anki2"))
    auth = other.sync_login("dev", "pw", settings.sync_endpoint)
    if other.sync_collection(auth, False).required in (2, 3):
        other.close_for_full_sync()
        other.full_upload_or_download(auth=auth, server_usn=None, upload=False)
        other.reopen(after_full_sync=True)
    other.media.write_data("hello.mp3", b"ID3" + bytes(500))
    other.sync_media(auth)
    while other.media_sync_status().active:
        time.sleep(0.1)
    other.close()
    sync(store, settings, "dev")
    deadline = time.time() + 15
    while time.time() < deadline and not (store.media_dir("dev") / "hello.mp3").exists():
        time.sleep(0.2)
    assert (store.media_dir("dev") / "hello.mp3").exists()
    store.close_all()


