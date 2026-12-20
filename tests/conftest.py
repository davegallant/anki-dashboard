import pytest
from cryptography.fernet import Fernet

from server.settings import Settings
from tests import syncserver


@pytest.fixture
def sync_server(tmp_path):
    proc, url = syncserver.start(tmp_path / "syncbase")
    yield url, syncserver.USERS
    proc.terminate()
    proc.wait(10)


@pytest.fixture
def settings(tmp_path, sync_server):
    return Settings(sync_endpoint=sync_server[0], data=tmp_path / "data",
                    secret_key=Fernet.generate_key().decode(), secure_cookies=False)
