"""Picade routes: admin-only, ROM files stay inside their system folder, volume is clamped and kept."""
import base64
import importlib
import io
import json
import os
import sys
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent.parent
AUTH = {"Authorization": "Basic " + base64.b64encode(b"admin:pw").decode()}
REMOTE = {"REMOTE_ADDR": "192.168.1.10"}


RA_SAMPLE = """config_save_on_exit = "false"
input_player1_a = "alt"
input_player1_b = "z"
input_player1_y = "shift"
input_player1_x = "ctrl"
input_player1_start = "space"
input_player1_select = "x"
input_player1_l = "escape"
input_player1_r = "enter"
input_enable_hotkey = "i"
input_exit_emulator = "space"
"""
ES_SAMPLE = """<?xml version="1.0"?>
<inputList>
  <inputConfig type="keyboard" deviceName="Keyboard" deviceGUID="-1">
    <input name="a" type="key" id="1073742050" value="1"/>
    <input name="start" type="key" id="32" value="1"/>
    <input name="up" type="key" id="1073741906" value="1"/>
  </inputConfig>
</inputList>
"""


@pytest.fixture
def picade(tmp_path, monkeypatch):
    cfg, rp = tmp_path / "config", tmp_path / "RetroPie"
    cfg.mkdir()
    (cfg / ".admin_password").write_text(generate_password_hash("pw"))
    (rp / "roms" / "nes").mkdir(parents=True)
    (rp / "roms" / "nes" / "old.nes").write_bytes(b"x" * 10)
    monkeypatch.setenv("PICADMIN_CONFIG", str(cfg))
    monkeypatch.setenv("PICADE_RETROPIE", str(rp))
    ra, es = tmp_path / "retroarch.cfg", tmp_path / "es_input.cfg"
    ra.write_text(RA_SAMPLE)
    es.write_text(ES_SAMPLE)
    monkeypatch.setenv("PICADE_RA_CFG", str(ra))
    monkeypatch.setenv("PICADE_ES_INPUT", str(es))
    sys.path.insert(0, str(ROOT / "app"))
    import picade as p
    p = importlib.reload(p)
    mixer = []
    p._run = lambda cmd, timeout=10: (mixer.append(cmd) or (0, "Front Left: 64 [55%]"))
    sys.modules["picade"] = p
    import server as s
    s = importlib.reload(s)
    return s.app.test_client(), p, rp, mixer


def get(c, url):
    return c.get(url, headers=AUTH, environ_base=REMOTE)


def test_admin_only(picade):
    c = picade[0]
    assert c.get("/api/picade/roms", environ_base=REMOTE).status_code == 401
    assert get(c, "/api/picade/roms").status_code == 200


def test_upload_list_delete(picade):
    c, _, rp, _ = picade
    r = c.post("/api/picade/roms/nes", headers=AUTH, environ_base=REMOTE,
               data={"files": [(io.BytesIO(b"rom"), "Zelda (EU).nes"), (io.BytesIO(b"y"), "old.nes")]},
               content_type="multipart/form-data")
    body = r.get_json()
    assert body["saved"] == ["Zelda (EU).nes"]
    assert body["skipped"] == [{"name": "old.nes", "why": "already there"}]
    assert (rp / "roms" / "nes" / "Zelda (EU).nes").read_bytes() == b"rom"
    names = [f["name"] for f in get(c, "/api/picade/roms/nes").get_json()["files"]]
    assert names == ["old.nes", "Zelda (EU).nes"]
    assert c.delete("/api/picade/roms/nes/old.nes", headers=AUTH, environ_base=REMOTE).status_code == 200
    assert not (rp / "roms" / "nes" / "old.nes").exists()


def test_paths_stay_inside(picade):
    c, _, rp, _ = picade
    (rp / "secret.txt").write_text("keep")
    for url in ("/api/picade/roms/..", "/api/picade/roms/NES", "/api/picade/roms/missing"):
        assert get(c, url).status_code in (400, 404)
    for url in ("/api/picade/roms/nes/..%2Fsecret.txt", "/api/picade/roms/nes/.hidden", "/api/picade/roms/nes/a%20b.nes"):
        assert c.delete(url, headers=AUTH, environ_base=REMOTE).status_code in (400, 404)
    assert (rp / "secret.txt").exists()


def test_volume_clamped_muted_and_kept(picade):
    c, p, _, mixer = picade
    last_set = lambda: [m for m in mixer if "sset" in m][-1][-1]
    r = c.post("/api/picade/volume", json={"volume": 150}, headers=AUTH, environ_base=REMOTE).get_json()
    assert r["volume"] == 100 and last_set() == "100%"
    r = c.post("/api/picade/volume", json={"muted": True}, headers=AUTH, environ_base=REMOTE).get_json()
    assert r["muted"] and r["volume"] == 100 and last_set() == "0%"
    assert p.load_state() == {"volume": 100, "muted": True}
    assert c.post("/api/picade/volume", json={"volume": "loud"}, headers=AUTH, environ_base=REMOTE).status_code == 400


def test_volume_with_a_control_token(picade, tmp_path):
    c, p, _, mixer = picade
    import hashlib
    (tmp_path / "config" / ".api_tokens").write_text(
        f"ha control {hashlib.sha256(b'tok-ctl').hexdigest()}\n"
        f"show message {hashlib.sha256(b'tok-msg').hexdigest()}\n")
    ctl, msg = {"Authorization": "Bearer tok-ctl"}, {"Authorization": "Bearer tok-msg"}
    r = c.post("/api/picade/volume", json={"volume": 40}, headers=ctl, environ_base=REMOTE)
    assert r.status_code == 200 and r.get_json()["volume"] == 40
    assert c.get("/api/picade/volume", headers=ctl, environ_base=REMOTE).status_code == 200
    assert c.post("/api/picade/volume", json={"volume": 10}, headers=msg, environ_base=REMOTE).status_code == 401
    assert c.get("/api/picade/roms", headers=ctl, environ_base=REMOTE).status_code == 401   # nothing else


def test_safe_name():
    sys.path.insert(0, str(ROOT / "app"))
    import picade as p
    assert p.safe_name("Legend of Zelda, The (USA) [!].nes") == "Legend of Zelda, The (USA) [!].nes"
    for bad in ("../x.nes", "a/b.nes", "a\\b.nes", ".hidden", "", "x\x00.nes", "a" * 201):
        assert p.safe_name(bad) is None, bad


def test_first_start_keeps_current_level(picade):
    _, p, _, mixer = picade
    assert not [m for m in mixer if "sset" in m]          # nothing forced on first start
    assert p.load_state() == {"volume": 55, "muted": False}  # adopted from amixer


def test_parse_percent():
    sys.path.insert(0, str(ROOT / "app"))
    import picade as p
    assert p.parse_percent("  Front Left: Playback 191 [75%] [-6.00dB]") == 75
    assert p.parse_percent("no level here") is None


def teardown_module():
    os.environ.pop("PICADE_RETROPIE", None)


# ── RomM ──

class FakeResp(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_romm_mapping(picade):
    _, p, rp, _ = picade
    (rp / "roms" / "megadrive").mkdir()
    assert p.retropie_system("genesis") == "megadrive"
    assert p.retropie_system("nes") == "nes"
    assert p.retropie_system("ps2") is None          # no folder on the Picade
    assert p.retropie_system("../etc") is None


def test_romm_unpack_stays_inside(picade, tmp_path):
    _, p, rp, _ = picade
    import zipfile
    z = tmp_path / "game.zip"
    with zipfile.ZipFile(z, "w") as w:
        w.writestr("Game (Disc 1).bin", b"1")
        w.writestr("../../evil.cue", b"x")
        w.writestr("sub/.hidden", b"h")
    dest = rp / "roms" / "nes"
    assert sorted(p.unpack_zip(z, dest)) == ["Game (Disc 1).bin", "evil.cue"]
    assert (dest / "evil.cue").exists() and not (rp / "evil.cue").exists()
    assert not (dest / ".hidden").exists()


def test_romm_connect_and_send(picade):
    c, p, rp, _ = picade
    bad = c.post("/api/picade/romm", json={"url": "ftp://x", "token": "t"}, headers=AUTH, environ_base=REMOTE)
    assert bad.status_code == 400
    calls = []

    def fake_get(path, conn=None, timeout=20):
        calls.append(path)
        if path == "/api/platforms":
            return FakeResp(b'[{"id": 3, "fs_slug": "nes", "name": "NES", "rom_count": 1}]')
        if path == "/api/roms/7":
            return FakeResp(b'{"fs_name": "Kid (USA).nes", "platform_fs_slug": "nes", "has_multiple_files": false}')
        if path.startswith("/api/roms/7/content/"):
            return FakeResp(b"ROMDATA", {"Content-Length": "7"})
        raise AssertionError(path)
    p.romm_get = fake_get
    ok = c.post("/api/picade/romm", json={"url": "http://192.168.1.10:8486", "token": "secret"}, headers=AUTH, environ_base=REMOTE)
    assert ok.get_json() == {"ok": True, "platforms": 1}
    assert get(c, "/api/picade/romm").get_json() == {"connected": True, "url": "http://192.168.1.10:8486"}
    p._jobs[7] = {"state": "starting", "done": 0, "total": 0, "error": None, "name": None, "system": None}
    p._send(7)
    assert p._jobs[7]["state"] == "done"
    assert (rp / "roms" / "nes" / "Kid (USA).nes").read_bytes() == b"ROMDATA"
    assert "/api/roms/7/content/Kid%20%28USA%29.nes" in calls


# ── buttons and profiles ──

SWAPPED = {"a": "button2", "b": "button5", "x": "button1", "y": "button4",
           "l": "escape", "r": "enter", "start": "start", "select": "coin"}


def post(c, url, body):
    return c.post(url, json=body, headers=AUTH, environ_base=REMOTE)


def test_buttons_read_and_save(picade, tmp_path):
    c, p, _, _ = picade
    r = get(c, "/api/picade/buttons").get_json()
    assert {f["id"]: f["button"] for f in r["functions"]}["start"] == "button3"
    assert r["hotkey"] == "coin" and r["combos"]["quit"] == "button3"
    assert post(c, "/api/picade/buttons", {"map": SWAPPED}).get_json()["ok"]
    ra = (tmp_path / "retroarch.cfg").read_text()
    assert 'input_player1_start = "o"' in ra and 'input_player1_select = "i"' in ra
    assert 'input_enable_hotkey = "i"' in ra and 'config_save_on_exit = "false"' in ra   # others untouched
    es = (tmp_path / "es_input.cfg").read_text()
    assert 'name="start" type="key" id="111"' in es and 'name="select" type="key" id="105"' in es
    assert 'name="up" type="key" id="1073741906"' in es
    assert len(list(tmp_path.glob("retroarch.cfg.bak-*"))) == 1


def test_buttons_refuse_duplicates_and_gaps(picade):
    c = picade[0]
    dup = dict(SWAPPED, select="start")
    assert "used twice: Start" in post(c, "/api/picade/buttons", {"map": dup}).get_json()["error"]
    gap = {k: v for k, v in SWAPPED.items() if k != "r"}
    assert post(c, "/api/picade/buttons", {"map": gap}).status_code == 400
    assert post(c, "/api/picade/buttons", {"map": dict(SWAPPED, a="laser")}).status_code == 400


def test_profiles(picade):
    c = picade[0]
    names = lambda: [x["name"] for x in get(c, "/api/picade/buttons/profiles").get_json()["profiles"]]
    assert names() == ["Picade default"]
    assert post(c, "/api/picade/buttons/profiles", {"name": "Street Fighter", "map": SWAPPED}).get_json()["ok"]
    assert names() == ["Picade default", "Street Fighter"]
    assert post(c, "/api/picade/buttons/profiles", {"name": "Picade default", "map": SWAPPED}).status_code == 400
    assert post(c, "/api/picade/buttons/profiles", {"name": "../x", "map": SWAPPED}).status_code == 400
    assert post(c, "/api/picade/buttons/profiles", {"name": "Bad", "map": dict(SWAPPED, a="start")}).status_code == 400
    assert c.delete("/api/picade/buttons/profiles/Street%20Fighter", headers=AUTH, environ_base=REMOTE).status_code == 200
    assert names() == ["Picade default"]


def test_live_presses(picade):
    import struct
    c, p, _, _ = picade
    ev = lambda t, code, v: struct.pack(p.EVENT, 0, 0, t, code, v)
    data = ev(1, 24, 1) + ev(0, 0, 0) + ev(1, 24, 0) + ev(1, 57, 2) + ev(1, 57, 1)   # start down/up, repeat, button3 down
    assert p.key_presses(data) == [24, 57]
    for code in p.key_presses(data):
        p.record_press(code)
    p.record_press(999)                                   # not a Picade key: ignored
    r = get(c, "/api/picade/buttons/live").get_json()
    assert [x["id"] for x in r["presses"]] == ["start", "button3"]
    assert get(c, f"/api/picade/buttons/live?after={r['seq']}").get_json()["presses"] == []


def test_layout(picade):
    c = picade[0]
    r = get(c, "/api/picade/buttons/layout").get_json()
    assert r["layout"] == {} and r["slots"][0] == {"id": "blue-top", "ask": "top blue button"}
    good = {"blue-top": "button3", "front-left": "coin"}
    assert post(c, "/api/picade/buttons/layout", {"layout": good}).get_json()["ok"]
    assert get(c, "/api/picade/buttons/layout").get_json()["layout"] == good
    assert post(c, "/api/picade/buttons/layout", {"layout": {"roof": "button1"}}).status_code == 400
    assert post(c, "/api/picade/buttons/layout", {"layout": {"blue-top": "button1", "pink-top": "button1"}}).status_code == 400


# ── scraping ──

ES_SETTINGS_SAMPLE = """<?xml version="1.0"?>
<bool name="ScrapeRatings" value="true" />
<int name="ScraperResizeWidth" value="400" />
<string name="Scraper" value="ScreenScraper" />
<string name="AudioDevice" value="PCM" />
"""


@pytest.fixture
def scraping(picade, tmp_path, monkeypatch):
    c, p, rp, mixer = picade
    es = tmp_path / "es_settings.cfg"
    es.write_text(ES_SETTINGS_SAMPLE)
    monkeypatch.setattr(p, "ES_SETTINGS", es)
    monkeypatch.setattr(p, "SKY_HOME", tmp_path / ".skyscraper")
    return c, p, es, tmp_path / ".skyscraper"


def test_es_scraper_settings(scraping):
    c, _, es, _ = scraping
    r = get(c, "/api/picade/scraper/es").get_json()
    assert r["source"] == "ScreenScraper" and r["ratings"] and r["width"] == 400 and r["height"] == 0
    ok = post(c, "/api/picade/scraper/es", {"source": "TheGamesDB", "ratings": False, "width": 0, "height": 300})
    assert ok.get_json()["ok"]
    text = es.read_text()
    assert '<string name="Scraper" value="TheGamesDB" />' in text and '<bool name="ScrapeRatings" value="false" />' in text
    assert '<int name="ScraperResizeHeight" value="300" />' in text and '<string name="AudioDevice" value="PCM" />' in text
    assert post(c, "/api/picade/scraper/es", {"source": "Google", "ratings": True, "width": 1, "height": 1}).status_code == 400


def test_skyscraper_logins(scraping):
    c, p, _, home = scraping
    assert post(c, "/api/picade/scraper/login", {"source": "thegamesdb", "value": "x"}).status_code == 400   # takes none
    assert post(c, "/api/picade/scraper/login", {"source": "igdb", "value": 'a"b'}).status_code == 400
    assert post(c, "/api/picade/scraper/login", {"source": "screenscraper", "value": "me:pw"}).get_json()["saved"]
    assert post(c, "/api/picade/scraper/login", {"source": "igdb", "value": "id:secret"}).get_json()["saved"]
    ini = (home / "config.ini").read_text()
    assert '[screenscraper]\nuserCreds="me:pw"' in ini and '[igdb]\nuserCreds="id:secret"' in ini
    sources = {s["id"]: s for s in get(c, "/api/picade/scraper").get_json()["sources"]}
    assert sources["igdb"]["saved"] and not sources["mobygames"]["saved"]
    assert "me:pw" not in get(c, "/api/picade/scraper").get_data(as_text=True)          # never sent back
    post(c, "/api/picade/scraper/login", {"source": "screenscraper", "value": ""})       # clear
    assert "me:pw" not in (home / "config.ini").read_text() and p.sky_creds() == {"igdb"}


def test_scrape_run_checks(scraping):
    c, p, _, _ = scraping
    assert post(c, "/api/picade/scraper/run", {"systems": [], "sources": ["thegamesdb"]}).status_code == 400
    assert post(c, "/api/picade/scraper/run", {"systems": ["nes"], "sources": ["myspace"]}).status_code == 400
    r = post(c, "/api/picade/scraper/run", {"systems": ["nes"], "sources": ["mobygames"]})
    assert r.status_code == 400 and "MobyGames" in r.get_json()["error"]
    p._sky_bin = lambda: None
    assert post(c, "/api/picade/scraper/run", {"systems": ["nes"], "sources": ["thegamesdb"]}).status_code == 409


# ── RomM: send a whole platform ──

def fake_platform(p, n=130, have=("g1.nes",)):
    """A RomM platform of n NES games, paged 100 at a time, plus the content downloads."""
    def get(path, conn=None, timeout=20):
        if path.startswith("/api/roms?"):
            from urllib.parse import parse_qs, urlparse
            off = int(parse_qs(urlparse(path).query)["offset"][0])
            items = [{"id": i, "fs_name": f"g{i}.nes", "platform_fs_slug": "nes", "fs_size_bytes": 10}
                     for i in range(off + 1, min(n, off + 100) + 1)]
            return FakeResp(json.dumps({"items": items, "total": n}).encode())
        if path.startswith("/api/roms/") and "/content/" not in path:
            i = int(path.rsplit("/", 1)[1])
            return FakeResp(json.dumps({"fs_name": f"g{i}.nes", "platform_fs_slug": "nes", "has_multiple_files": False}).encode())
        return FakeResp(b"x" * 10, {"Content-Length": "10"})
    p.romm_get = get
    p.romm_conn = lambda: {"url": "http://r", "token": "t"}
    for h in have:
        (p.ROMS / "nes" / h).write_bytes(b"x")


def test_send_platform_queues_missing_and_copies(picade):
    import time as _t
    c, p, rp, _ = picade
    fake_platform(p)
    s = get(c, "/api/picade/romm/platform-summary?platform=1").get_json()
    assert s["missing"] == 129 and s["bytes"] == 1290 and s["fits"]           # 130 games, 1 already there, 2 pages
    r = post(c, "/api/picade/romm/send-platform", {"platform": 1}).get_json()
    assert r["queued"] == 129
    for _ in range(100):
        if all(j["state"] == "done" for j in p._jobs.values()):
            break
        _t.sleep(0.05)
    assert len(list((rp / "roms" / "nes").glob("g*.nes"))) == 130
    assert get(c, "/api/picade/romm/platform-summary?platform=1").get_json()["missing"] == 0


def test_send_platform_checks_space_and_stops(picade, monkeypatch):
    import shutil as _sh
    c, p, _, _ = picade
    fake_platform(p, n=5, have=())
    monkeypatch.setattr(_sh, "disk_usage", lambda path: _sh._ntuple_diskusage(100, 0, p.DISK_MARGIN + 20))
    r = post(c, "/api/picade/romm/send-platform", {"platform": 1})
    assert r.status_code == 409 and "not enough space" in r.get_json()["error"]
    # stop: queue without a worker, then stop it
    p._queue[:] = [7, 8]
    p._jobs.update({7: {"state": "queued"}, 8: {"state": "queued"}})
    assert post(c, "/api/picade/romm/stop-queue", {}).get_json()["stopped"] == 2
    assert p._jobs[7]["state"] == p._jobs[8]["state"] == "cancelled" and p._queue == []


def test_page_layout(picade):
    c = picade[0]
    assert get(c, "/api/picade/page-layout").get_json() == {"layout": None}
    good = {"order": ["sound", "roms", "btn", "es", "romm", "scr", "m"], "wide": ["roms", "m"]}
    assert post(c, "/api/picade/page-layout", {"layout": good}).get_json()["ok"]
    assert get(c, "/api/picade/page-layout").get_json()["layout"] == dict(good, wide=["m", "roms"])   # stored sorted
    assert post(c, "/api/picade/page-layout", {"layout": {"order": ["roms"], "wide": []}}).status_code == 400
    assert post(c, "/api/picade/page-layout", {"layout": dict(good, wide=["kitchen"])}).status_code == 400
    assert post(c, "/api/picade/page-layout", {"layout": None}).get_json()["layout"] is None    # reset
    assert get(c, "/api/picade/page-layout").get_json() == {"layout": None}
