import json

import httpx

from scripts import sync


def test_update(monkeypatch, tmp_path):
    pin = tmp_path / "upstream.json"
    version = tmp_path / "VERSION"
    version.write_text("1.0.2")
    (tmp_path / "blu_point").mkdir()
    metadata = tmp_path / "blu_point/config.yaml"
    metadata.write_text('version: "1.0.2"')
    for filename in (".env.example", "compose.yaml"):
        (tmp_path / filename).write_text("ps5-blu-point-server:1.0.2")
    old = {"commit": "1" * 40, "release": "v1"}
    new = {"commit": "2" * 40, "release": "v2"}
    pin.write_text(json.dumps(old))
    monkeypatch.setattr(sync, "latest", lambda _: old)
    sync.sync(tmp_path, "test")
    assert not (tmp_path / "summary.md").exists()
    monkeypatch.setattr(sync, "latest", lambda _: new)
    monkeypatch.setattr(
        sync.httpx,
        "get",
        lambda *a, **k: httpx.Response(200, json={"ahead_by": 3, "behind_by": 0}),
    )
    sync.sync(tmp_path, "test")
    assert json.loads(pin.read_text()) == new
    assert version.read_text().strip() == "1.0.3"
    assert metadata.read_text() == 'version: "1.0.3"'
    assert "3 commits ahead" in (tmp_path / "summary.md").read_text()
    assert (tmp_path / ".env.example").read_text().endswith(":1.0.3")
    assert json.loads((tmp_path / "upstream.previous.json").read_text()) == old
    assert "Dependencies" in (tmp_path / "summary.md").read_text()


def test_upstream_response(monkeypatch):
    import pytest

    from app import upstream

    def query(sha):
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, json={"sha": sha, "tag_name": "v2"})
        )
        constructor = httpx.Client
        with monkeypatch.context() as m:
            m.setattr(
                upstream.httpx,
                "Client",
                lambda **kw: constructor(transport=transport, **kw),
            )
            return upstream.latest()

    assert query("a" * 40)["release"] == "v2"
    with pytest.raises(ValueError):
        query("truncated")
