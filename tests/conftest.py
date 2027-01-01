import pytest
from fastapi.testclient import TestClient

from app import main

from .test_app import HEADERS, HOST


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "latest", lambda: {"commit": "1" * 40, "release": "test"})
    monkeypatch.setattr(main, "HOSTS", ["localhost:8787"])
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as c:
        yield c
