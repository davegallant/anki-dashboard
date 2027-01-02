import threading

from server.profiles import ProfileStore


def test_auth_roundtrip_is_encrypted(settings):
    store = ProfileStore(settings)
    store.save_auth("dev", "HKEY123", settings.sync_endpoint)
    assert store.exists("dev")
    assert b"HKEY123" not in (settings.data / "profiles" / "dev" / "auth").read_bytes()
    a = store.auth("dev")
    assert (a.hkey, a.endpoint) == ("HKEY123", settings.sync_endpoint)


def test_open_col_is_exclusive(settings):
    store = ProfileStore(settings)
    order = []
    with store.open_col("dev") as col:
        t = threading.Thread(target=lambda: (store.open_col("dev").__enter__(), order.append("second")))
        t.start()
        t.join(0.2)
        order.append("first")
        assert col.note_count() == 0
    t.join(2)
    assert order == ["first", "second"]


def test_ended_review_ignores_late_heartbeats_but_a_new_review_can_open(settings):
    store = ProfileStore(settings)
    store.review_heartbeat("dev", "review-1")
    store.review_end("dev", "review-1")

    store.review_heartbeat("dev", "review-1")
    assert not store.review_active("dev")

    store.review_heartbeat("dev", "review-2")
    assert store.review_active("dev")


def test_rejects_unsafe_usernames(settings):
    import pytest
    with pytest.raises(ValueError):
        ProfileStore(settings).col_path("../x")


def test_open_col_is_reused_and_closed(settings):
    store = ProfileStore(settings)
    with store.open_col("dev") as a:
        pass
    with store.open_col("dev") as b:
        assert b is a and b.db is not None
    assert store.media_dir("dev") == store.col_path("dev").parent / "collection.media"
    store.close_all()
    with store.open_col("dev") as c:
        assert c is not a
    store.close_all()
