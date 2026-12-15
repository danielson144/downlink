import json
import time

import diagnostics as diag


def test_config(tmp_path):
    assert diag.settings(tmp_path) == (diag.DEFAULTS, False)
    path = tmp_path / "diagnostics.json"
    path.write_text('{"enabled":false,"files":2}')
    diag.start(tmp_path)
    assert diag.active is None
    assert diag.settings(tmp_path)[0]["files"] == 2
    path.write_text('{"files":true}')
    assert diag.settings(tmp_path) == (diag.DEFAULTS, True)


def test_limits_controls_export_and_recovery(tmp_path, monkeypatch):
    rec = diag.Recorder(tmp_path, dict(files=2, file_mib=1))
    monkeypatch.setattr(diag, "active", rec)
    root = rec.root
    root.touch()  # Storage unavailable
    diag.emit("engine.failed", level="error")
    rec.flush()
    assert rec.failed and rec.dropped
    root.unlink()
    for _ in range(2100):
        diag.emit("db.query", ms=3)
    diag.emit("engine.timeout", level="error", job="private hash", op="private url", text="private")
    assert rec.normal.qsize() == 2048 and rec.urgent.qsize() == 1
    rec.flush(final=True)
    rows = list(diag.records(root))
    assert {"engine.timeout", "log.recovered", "log.dropped"} <= {r["event"] for r in rows}
    assert "private" not in rec.path(0).read_text()
    assert next(r for r in rows if r["event"] == "db.query")["count"] == 2048
    with rec.path(0).open("a") as f:
        f.write('broken\n{"event":"http.end","text":"private","op":"private"}\n')
    assert "private" not in json.dumps(list(diag.records(root)))
    rec.limit = 350
    for _ in range(8):
        diag.emit("transfer.submit", job="x")
        rec.flush()
    assert len(list(root.glob("*.jsonl"))) == 2
    assert all(p.stat().st_size <= rec.limit for p in root.glob("*.jsonl"))
    (root / "verbose").touch()
    rec.last_control = 0
    rec.flush()
    assert diag.verbose()
    rec.verbose_until = time.monotonic() - 1
    assert not diag.verbose()
    (root / "clear").touch()
    rec.last_control = 0
    rec.flush()
    assert not any(r["event"] == "transfer.submit" for r in diag.records(root))

def test_timeout_and_retry_trace(tmp_path, monkeypatch):
    import httpx
    import pytest
    from fastapi import HTTPException
    from engine import QBittorrent
    rec = diag.Recorder(tmp_path, diag.DEFAULTS)
    monkeypatch.setattr(diag, "active", rec)
    responses = iter([httpx.Response(403), httpx.Response(200, text="Ok."),
                      httpx.Response(200, text="v5.1.0")])

    def respond(request):
        answer = next(responses, None)
        if answer is None:
            raise httpx.ReadTimeout("secret host")
        return answer

    engine = QBittorrent(dict(port=1, username="private", password="private"), httpx.MockTransport(respond))
    engine.ready = True
    with pytest.raises(HTTPException) as error:
        engine.request("torrents/info?token=private")
    assert error.value.status_code == 503
    engine.client.close()
    rec.flush(final=True)
    events = [r["event"] for r in diag.records(rec.root)]
    assert {"engine.retry", "engine.ready", "engine.timeout", "engine.failed"} <= set(events)
    assert "private" not in rec.path(0).read_text()
    assert "secret" not in rec.path(0).read_text()
