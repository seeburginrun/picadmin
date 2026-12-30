"""The server around the Picade routes: login, control tokens and the maintenance helper."""
import base64
import hashlib
import os
import importlib
import subprocess
import sys
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent.parent
ENV = {"REMOTE_ADDR": "192.168.1.10"}
CTL = {"Authorization": "Bearer tok-ctl"}


def server(tmp_path, monkeypatch):
    monkeypatch.setenv("PICADMIN_CONFIG", str(tmp_path))
    monkeypatch.setenv("PICADE_RETROPIE", str(tmp_path / "RetroPie"))
    (tmp_path / ".admin_password").write_text(generate_password_hash("pw"))
    (tmp_path / ".api_tokens").write_text(f"ha control {hashlib.sha256(b'tok-ctl').hexdigest()}\n")
    sys.path.insert(0, str(ROOT / "app"))
    import picade
    importlib.reload(picade)
    picade.get_mixer = lambda: None
    import server as s
    return importlib.reload(s)


def test_admin_page_needs_login(tmp_path, monkeypatch):
    c = server(tmp_path, monkeypatch).app.test_client()
    assert c.get("/admin", environ_base=ENV).status_code == 401
    assert c.get("/admin", headers=CTL, environ_base=ENV).status_code == 401


def test_screen_goes_through_maint(tmp_path, monkeypatch):
    s = server(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(s.subprocess, "run", lambda cmd, **kw: calls.append(cmd)
                        or subprocess.CompletedProcess(cmd, 0, "Screen off.", ""))
    r = s.app.test_client().post("/api/action", json={"action": "screen-off"}, headers=CTL, environ_base=ENV)
    assert r.get_json() == {"ok": True, "output": "Screen off."}
    assert calls == [["sudo", "-n", s.MAINT, "screen-off"]]


def test_control_token_cannot_reboot(tmp_path, monkeypatch):
    s = server(tmp_path, monkeypatch)
    monkeypatch.setattr(s.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("ran")))
    r = s.app.test_client().post("/api/action", json={"action": "reboot"}, headers=CTL, environ_base=ENV)
    assert r.status_code == 403


@pytest.mark.skipif(not hasattr(os, "getloadavg"), reason="Linux only, like the Picade")
def test_status_has_what_the_page_reads(tmp_path, monkeypatch):
    s = server(tmp_path, monkeypatch)
    r = s.app.test_client().get("/api/status", headers=CTL, environ_base=ENV)
    assert r.status_code == 401         # a control token can't read status
    auth = {"Authorization": "Basic " + base64.b64encode(b"admin:pw").decode()}
    st = s.app.test_client().get("/api/status", headers=auth, environ_base=ENV).get_json()
    assert {"hostname", "ip", "app_version", "throttled", "cpu_temp", "load", "disk_total", "uptime"} <= set(st)


def test_pause_after_wrong_passwords(tmp_path, monkeypatch):
    s = server(tmp_path, monkeypatch)
    c = s.app.test_client()

    def status(password, env=ENV):
        login = {"Authorization": "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()}
        return c.get("/admin", headers=login, environ_base=env).status_code

    assert [status("old") for _ in range(15)] == [401] * 15     # one stale password isn't guessing
    assert [status(f"guess{i}") for i in range(9)] == [401] * 9
    assert status("pw") == 429                                  # even the right one waits
    assert c.get("/admin", environ_base=ENV).status_code == 401
    assert c.post("/api/action", json={"action": "reboot"}, headers=CTL, environ_base=ENV).status_code == 403
    assert status("pw", {"REMOTE_ADDR": "192.168.1.11"}) == 200  # nobody else is locked out
    now = s.time.monotonic()
    monkeypatch.setattr(s.time, "monotonic", lambda: now + 61)
    assert status("pw") == 200
