"""Picade (RetroPie on a Pi 5): ROMs, volume, EmulationStation and updates for the admin page.

Registered by server.py. Runs as the RetroPie user, so ROMs and
the sound mixer need no root; OS and emulator updates go through picadmin-maint.
"""
import datetime as dt
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml
from flask import Blueprint, Response, abort, jsonify, request

log = logging.getLogger("picadmin.picade")
bp = Blueprint("picade", __name__)

RETROPIE = Path(os.environ.get("PICADE_RETROPIE", Path.home() / "RetroPie"))
ROMS = RETROPIE / "roms"
SAVES = RETROPIE / "saves"
SETUP = Path(os.environ.get("PICADE_SETUP", Path.home() / "RetroPie-Setup"))
ES_BIN = "/opt/retropie/supplementary/emulationstation/emulationstation"
MIXER_CARD = os.environ.get("PICADE_MIXER_CARD", "0")
MIXER = os.environ.get("PICADE_MIXER", "PCM")          # the softvol control in /etc/asound.conf
PIBACKUP_URL = os.environ.get("PICADE_PIBACKUP_URL", "").rstrip("/")   # e.g. http://192.168.1.10:8750
PIBACKUP_NAME = os.environ.get("PICADE_PIBACKUP_NAME", "picade")
SYSTEM = re.compile(r"^[a-z0-9][a-z0-9_+-]{0,40}$")
BAD_NAME = re.compile(r"[\x00-\x1f\x7f/\\]")

# Uploads are spooled to disk next to the ROMs, not to /tmp (a RAM disk on Debian 13)
UPLOADS = RETROPIE / ".uploads"

_state_file = None          # set by init(): CONFIG / "picade.yaml"
_maint = None               # set by init(): the picadmin-maint path
_admin = None               # set by init(): server.py's admin check (login or a local caller)
_scopes = None              # set by init(): server.py's token_scopes (a machine token's scopes)
# The only Picade routes a machine token may use: volume, with the "control" scope (Home Assistant).
TOKEN_ROUTES = {"picade.api_volume": "control", "picade.api_volume_set": "control"}
_update = {"state": "idle", "what": None, "step": "", "started": None, "error": None}
_lock = threading.Lock()


def init(config_dir, maint, admin, scopes=None):
    """Wire paths and the admin and token checks from server.py, and put the saved volume back."""
    global _state_file, _maint, _admin, _scopes
    _scopes = scopes
    _state_file = Path(config_dir) / "picade.yaml"
    _maint = maint
    _admin = admin
    UPLOADS.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(UPLOADS)
    if not _state_file.exists():        # first start: keep whatever level the Picade has now
        now = get_mixer()
        if now is not None:
            save_state({"volume": now, "muted": False})
        return
    st = load_state()
    set_mixer(0 if st["muted"] else st["volume"])


@bp.before_request
def _need_admin():
    """Every Picade route is admin-only (the page's login, or a call from the Pi itself), except
    volume, which a machine token with the "control" scope may also use."""
    need = TOKEN_ROUTES.get(request.endpoint or "")
    if need and _scopes is not None and need in _scopes():
        return None
    if _admin is None or not _admin():
        return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="picadmin"'})
    return None


# ── saved state ─────────────────────────────────────────

def load_state():
    try:
        data = yaml.safe_load(_state_file.read_text()) or {}
    except (OSError, AttributeError, yaml.YAMLError):
        data = {}
    vol = data.get("volume", 70)
    return {"volume": max(0, min(100, int(vol))) if str(vol).isdigit() else 70,
            "muted": bool(data.get("muted", False))}


def save_state(st):
    tmp = _state_file.with_suffix(".tmp")
    tmp.write_text("# Picade sound: written by the admin page\n" + yaml.safe_dump(st))
    os.replace(tmp, _state_file)


# ── sound ───────────────────────────────────────────────

def _run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def parse_percent(amixer_out):
    """The first [NN%] in amixer's output, or None."""
    m = re.search(r"\[(\d{1,3})%\]", amixer_out or "")
    return int(m.group(1)) if m else None


def get_mixer():
    code, out = _run(["amixer", "-c", MIXER_CARD, "sget", MIXER])
    return parse_percent(out) if code == 0 else None


def set_mixer(pct):
    code, out = _run(["amixer", "-q", "-c", MIXER_CARD, "sset", MIXER, f"{int(pct)}%"])
    if code != 0:
        log.warning("amixer: %s", out)
    return code == 0


@bp.get("/api/picade/volume")
def api_volume():
    st = load_state()
    return jsonify(volume=st["volume"], muted=st["muted"], mixer=get_mixer(), control=MIXER)


@bp.post("/api/picade/volume")
def api_volume_set():
    body = request.get_json(force=True) or {}
    st = load_state()
    if "volume" in body:
        try:
            st["volume"] = max(0, min(100, int(body["volume"])))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="volume must be 0 to 100"), 400
    if "muted" in body:
        st["muted"] = bool(body["muted"])
    ok = set_mixer(0 if st["muted"] else st["volume"])
    save_state(st)
    return jsonify(ok=ok, **st, mixer=get_mixer())


# ── ROMs ────────────────────────────────────────────────

def system_dir(system):
    if not SYSTEM.match(system or ""):
        abort(400, "invalid system name")
    d = ROMS / system
    if not d.is_dir():
        abort(404, "no such system")
    return d


def safe_name(name):
    """A ROM file name as given (ROM sets use spaces, brackets and commas), or None if it
    could leave the folder or hide: no separators, control characters or leading dot."""
    name = (name or "").strip()
    if not name or name.startswith(".") or len(name) > 200 or BAD_NAME.search(name):
        return None
    return name


def rom_path(system, name):
    """A ROM file inside its system folder; never outside it."""
    d = system_dir(system)
    clean = safe_name(name)
    if clean is None or clean != name:
        abort(400, "invalid file name")
    p = (d / clean).resolve()
    if p.parent != d.resolve():
        abort(400, "invalid file name")
    return p


def list_systems():
    out = []
    for d in sorted(p for p in ROMS.iterdir() if p.is_dir() and SYSTEM.match(p.name)) if ROMS.is_dir() else []:
        files = [f for f in d.iterdir() if f.is_file() and not f.name.startswith(".")]
        out.append({"system": d.name, "count": len(files), "bytes": sum(f.stat().st_size for f in files)})
    return out


@bp.get("/api/picade/roms")
def api_roms():
    return jsonify(systems=list_systems())


@bp.get("/api/picade/roms/<system>")
def api_roms_system(system):
    d = system_dir(system)
    files = sorted((f for f in d.iterdir() if f.is_file() and not f.name.startswith(".")), key=lambda f: f.name.lower())
    return jsonify(system=system, files=[{"name": f.name, "bytes": f.stat().st_size,
                                         "modified": int(f.stat().st_mtime)} for f in files])


@bp.post("/api/picade/roms/<system>")
def api_roms_upload(system):
    d = system_dir(system)
    replace = request.args.get("replace") == "1"
    saved, skipped = [], []
    for up in request.files.getlist("files"):
        name = safe_name(up.filename)
        if name is None:
            skipped.append({"name": up.filename, "why": "invalid name"})
            continue
        dest = d / name
        if dest.exists() and not replace:
            skipped.append({"name": name, "why": "already there"})
            continue
        tmp = d / f".{name}.part"
        up.save(tmp)
        os.replace(tmp, dest)
        saved.append(name)
    if saved:
        log.info("ROMs added to %s: %s", system, ", ".join(saved))
    return jsonify(ok=bool(saved) or not skipped, saved=saved, skipped=skipped)


@bp.delete("/api/picade/roms/<system>/<name>")
def api_roms_delete(system, name):
    p = rom_path(system, name)
    if not p.is_file():
        abort(404)
    p.unlink()
    log.info("ROM deleted: %s/%s", system, name)
    return jsonify(ok=True)


# ── EmulationStation ────────────────────────────────────

def es_running():
    return _run(["pgrep", "-f", f"^{ES_BIN}"])[0] == 0


@bp.post("/api/picade/es-restart")
def api_es_restart():
    """RetroPie's emulationstation.sh starts ES again when /tmp/es-restart exists."""
    if not es_running():
        return jsonify(ok=False, error="EmulationStation isn't running"), 409
    Path("/tmp/es-restart").touch()
    code, out = _run(["pkill", "-f", f"^{ES_BIN}"])
    return jsonify(ok=code == 0, output="EmulationStation is restarting." if code == 0 else out)


# ── status ──────────────────────────────────────────────

def setup_version():
    code, out = _run(["git", "-C", str(SETUP), "log", "-1", "--format=%h %cs"])
    return out if code == 0 else None


@bp.get("/api/picade/status")
def api_picade_status():
    saves = [f for f in SAVES.rglob("*") if f.is_file()] if SAVES.is_dir() else []
    st = load_state()
    return jsonify(es_running=es_running(), retropie_setup=setup_version(),
                   roms=list_systems(), saves={"dir": str(SAVES), "count": len(saves)},
                   volume=st["volume"], muted=st["muted"], update=dict(_update),
                   backup_first=bool(PIBACKUP_URL))


# ── updates (backup first, then picadmin-maint) ───────────────

def _pibackup_lite_ok_since(since):
    """True once Pi backups reports a lite backup of this Pi finished after `since`."""
    with urllib.request.urlopen(f"{PIBACKUP_URL}/api/status", timeout=10) as r:
        data = json.load(r)
    for b in data.get("backups", []):
        if b.get("pi") == PIBACKUP_NAME and b.get("level") == "lite":
            last = b.get("last_ok")
            if last and dt.datetime.fromisoformat(str(last)).timestamp() >= since:
                return True
            if b.get("state") == "failed" and not data.get("running"):
                raise RuntimeError("Pi backups reports the lite backup failed")
    return False


def backup_first():
    started = time.time() - 5
    req = urllib.request.Request(f"{PIBACKUP_URL}/run/{PIBACKUP_NAME}/lite", method="POST", data=b"")
    try:
        urllib.request.urlopen(req, timeout=15)
    except urllib.error.HTTPError as e:
        if e.code not in (303, 409):        # 303 = started; 409 = another backup running, wait for it
            raise RuntimeError(f"Pi backups refused the backup (HTTP {e.code})") from e
    deadline = time.time() + 30 * 60
    while time.time() < deadline:
        if _pibackup_lite_ok_since(started):
            return
        time.sleep(15)
    raise RuntimeError("the backup didn't finish within 30 minutes")


def _do_update(what):
    try:
        if PIBACKUP_URL:
            _update["step"] = "Backing up (lite) first"
            backup_first()
        _update["step"] = "Updating"
        action = {"os": "update-os", "emulators": "update-retropie"}[what]
        code, out = _run(["sudo", "-n", _maint, action], timeout=60)
        if code != 0:
            raise RuntimeError(out or "picadmin-maint failed")
        _update.update(state="running", step=out)
    except Exception as e:  # noqa: BLE001 - shown to the user as is
        log.warning("update %s: %s", what, e)
        _update.update(state="failed", error=str(e), step="")


@bp.post("/api/picade/update")
def api_update():
    what = (request.get_json(force=True) or {}).get("what")
    if what not in ("os", "emulators"):
        return jsonify(ok=False, error="what must be os or emulators"), 400
    with _lock:
        if _update["state"] == "working":
            return jsonify(ok=False, error="an update is already starting"), 409
        _update.update(state="working", what=what, step="Starting", started=int(time.time()), error=None)
    threading.Thread(target=_do_update, args=(what,), daemon=True).start()
    return jsonify(ok=True, update=dict(_update))


# ── RomM (games from the library on reddwarf) ───────────
# Connection: config/.romm (url + a RomM client token with platforms.read and roms.read),
# written by the page, mode 0600. Games are copied into the RetroPie folder, so they play
# without the network.

#: RomM platform folder (fs_slug) -> RetroPie system folder, where the names differ
ROMM_TO_RETROPIE = {
    "genesis": "megadrive", "sms": "mastersystem", "neogeoaes": "neogeo", "neo-geo-pocket": "ngp",
    "neo-geo-pocket-color": "ngpc", "ngc": "gc", "dc": "dreamcast", "jaguar": "atarijaguar",
    "g-and-w": "gameandwatch", "pokemon-mini": "pokemini", "lynx": "atarilynx", "tg16": "pcengine",
    "colecovision": "coleco", "sg1000": "sg-1000", "zx-spectrum": "zxspectrum", "acpc": "amstradcpc",
}
_jobs = {}                  # rom id -> {name, system, state, done, total, error}


def _romm_file():
    return _state_file.parent / ".romm"


def romm_conn():
    try:
        data = yaml.safe_load(_romm_file().read_text()) or {}
    except (OSError, yaml.YAMLError):
        return None
    return data if data.get("url") and data.get("token") else None


def retropie_system(fs_slug):
    """The Picade folder for a RomM platform, or None if the Picade has no such system."""
    for name in (ROMM_TO_RETROPIE.get(fs_slug), fs_slug):
        if name and SYSTEM.match(name) and (ROMS / name).is_dir():
            return name
    return None


def romm_get(path, conn=None, timeout=20):
    conn = conn or romm_conn()
    if not conn:
        abort(409, "RomM isn't connected")
    req = urllib.request.Request(conn["url"] + path, headers={"Authorization": f"Bearer {conn['token']}"})
    return urllib.request.urlopen(req, timeout=timeout)


@bp.get("/api/picade/romm")
def api_romm():
    conn = romm_conn()
    return jsonify(connected=bool(conn), url=conn["url"] if conn else None)


@bp.post("/api/picade/romm")
def api_romm_connect():
    body = request.get_json(force=True) or {}
    url, token = str(body.get("url", "")).strip().rstrip("/"), str(body.get("token", "")).strip()
    if not re.match(r"^https?://[^\s/]+$", url) or not token:
        return jsonify(ok=False, error="give RomM's address (http://host:port) and a client token"), 400
    conn = {"url": url, "token": token}
    try:
        with romm_get("/api/platforms", conn) as r:
            count = len(json.load(r))
    except urllib.error.HTTPError as e:
        return jsonify(ok=False, error=f"RomM said HTTP {e.code}: check the token and its scopes"), 400
    except (OSError, ValueError) as e:
        return jsonify(ok=False, error=f"couldn't reach RomM: {e}"), 400
    f, tmp = _romm_file(), _romm_file().with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(yaml.safe_dump(conn))
    os.replace(tmp, f)
    return jsonify(ok=True, platforms=count)


@bp.delete("/api/picade/romm")
def api_romm_disconnect():
    _romm_file().unlink(missing_ok=True)
    return jsonify(ok=True)


@bp.get("/api/picade/romm/platforms")
def api_romm_platforms():
    try:
        with romm_get("/api/platforms") as r:
            plats = json.load(r)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return jsonify(ok=False, error=f"RomM: {e}"), 502
    out = [{"id": p["id"], "name": p.get("display_name") or p.get("name") or p.get("fs_slug"),
            "fs_slug": p.get("fs_slug"), "roms": p.get("rom_count", 0), "system": retropie_system(p.get("fs_slug"))}
           for p in plats if p.get("rom_count")]
    return jsonify(platforms=sorted(out, key=lambda p: (p["system"] is None, str(p["name"]).lower())))


@bp.get("/api/picade/romm/roms")
def api_romm_roms():
    try:
        pid = int(request.args.get("platform", ""))
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        return jsonify(ok=False, error="platform and offset must be numbers"), 400
    q = urllib.parse.urlencode({"platform_ids": pid, "search_term": request.args.get("q", "")[:100],
                                "order_by": "name", "limit": 50, "offset": offset, "with_total": "true"})
    try:
        with romm_get(f"/api/roms?{q}") as r:
            page = json.load(r)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return jsonify(ok=False, error=f"RomM: {e}"), 502
    items = []
    for it in page.get("items", []):
        system = retropie_system(it.get("platform_fs_slug") or it.get("platform_slug"))
        name = it.get("fs_name") or ""
        here = bool(system and safe_name(name) and (ROMS / system / name).exists())
        items.append({"id": it["id"], "name": it.get("name") or name, "file": name,
                      "bytes": it.get("fs_size_bytes"), "multi": bool(it.get("has_multiple_files")),
                      "system": system, "on_picade": here, "job": _jobs.get(it["id"])})
    return jsonify(items=items, total=page.get("total", len(items)), offset=offset)


def unpack_zip(zip_path, dest_dir):
    """Unpack RomM's zip of a multi-file game flat into dest_dir; names checked like uploads."""
    import zipfile
    written = []
    with zipfile.ZipFile(zip_path) as z:
        for member in z.infolist():
            base = safe_name(Path(member.filename).name)
            if member.is_dir() or not base:
                continue
            with z.open(member) as src, open(dest_dir / base, "wb") as dst:
                while chunk := src.read(1 << 20):
                    dst.write(chunk)
            written.append(base)
    return written


def _send(rom_id):
    job = _jobs[rom_id]
    tmp = None
    try:
        with romm_get(f"/api/roms/{rom_id}") as r:
            rom = json.load(r)
        system = retropie_system(rom.get("platform_fs_slug") or rom.get("platform_slug"))
        name = safe_name(rom.get("fs_name"))
        if not system or not name:
            raise RuntimeError("the Picade has no folder for this platform, or the file name is unsafe")
        job.update(system=system, name=name, state="downloading")
        dest_dir = ROMS / system
        tmp = dest_dir / f".{rom_id}.part"
        with romm_get(f"/api/roms/{rom_id}/content/{urllib.parse.quote(name)}", timeout=60) as r, open(tmp, "wb") as out:
            job["total"] = int(r.headers.get("Content-Length") or rom.get("fs_size_bytes") or 0)
            while chunk := r.read(1 << 20):
                out.write(chunk)
                job["done"] += len(chunk)
        if rom.get("has_multiple_files"):     # RomM zips multi-file games (discs and their cue files)
            unpack_zip(tmp, dest_dir)
            tmp.unlink()
        else:
            os.replace(tmp, dest_dir / name)
        job["state"] = "done"
        log.info("RomM: %s -> %s", name, system)
    except Exception as e:  # noqa: BLE001 - shown on the page
        job.update(state="failed", error=str(e))
        log.warning("RomM send %s: %s", rom_id, e)
        if tmp is not None:
            tmp.unlink(missing_ok=True)


@bp.post("/api/picade/romm/send")
def api_romm_send():
    try:
        rom_id = int((request.get_json(force=True) or {}).get("id"))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="id must be a number"), 400
    if not romm_conn():
        return jsonify(ok=False, error="RomM isn't connected"), 409
    if _jobs.get(rom_id, {}).get("state") in ("queued", "starting", "downloading"):
        return jsonify(ok=False, error="already copying or queued"), 409
    _jobs[rom_id] = {"state": "starting", "done": 0, "total": 0, "error": None, "name": None, "system": None}
    threading.Thread(target=_send, args=(rom_id,), daemon=True).start()
    return jsonify(ok=True)


@bp.get("/api/picade/romm/jobs")
def api_romm_jobs():
    return jsonify(jobs={str(k): v for k, v in _jobs.items()})


# ── buttons (RetroArch player 1 and EmulationStation, keyboard via the Picade HAT) ──
# The HAT's dtoverlay turns each button into a key; remapping here changes which key each game
# function listens to, in both RetroArch (games) and EmulationStation (menus). No reboot.

RA_CFG = Path(os.environ.get("PICADE_RA_CFG", "/opt/retropie/configs/all/retroarch.cfg"))
ES_INPUT = Path(os.environ.get("PICADE_ES_INPUT", "/opt/retropie/configs/all/emulationstation/es_input.cfg"))

#: physical buttons: id -> (label, RetroArch key name, SDL keycode for EmulationStation)
BUTTONS = {
    "button1": ("Button 1", "ctrl", 1073742048), "button2": ("Button 2", "alt", 1073742050),
    "button3": ("Button 3", "space", 32), "button4": ("Button 4", "shift", 1073742049),
    "button5": ("Button 5", "z", 122), "button6": ("Button 6", "x", 120),
    "enter": ("Enter", "enter", 13), "escape": ("Escape", "escape", 27),
    "coin": ("Coin", "i", 105), "start": ("Start", "o", 111),
}
#: game functions: id -> (label, RetroArch input name, EmulationStation input name)
FUNCTIONS = {
    "a": ("A", "a", "a"), "b": ("B", "b", "b"), "x": ("X", "x", "x"), "y": ("Y", "y", "y"),
    "l": ("L", "l", "pageup"), "r": ("R", "r", "pagedown"),
    "start": ("Start", "start", "start"), "select": ("Select", "select", "select"),
}
_KEY_TO_BUTTON = {v[1]: k for k, v in BUTTONS.items()}


def _ra_get(text, key):
    m = re.search(rf'^{re.escape(key)}\s*=\s*"([^"]*)"', text, re.M)
    return m.group(1) if m else None


def _ra_set(text, key, value):
    line = f'{key} = "{value}"'
    pat = rf'^{re.escape(key)}\s*=.*$'
    return re.sub(pat, line, text, count=1, flags=re.M) if re.search(pat, text, re.M) else text.rstrip("\n") + "\n" + line + "\n"


def current_buttons():
    text = RA_CFG.read_text() if RA_CFG.exists() else ""
    mapping = {f: _KEY_TO_BUTTON.get(_ra_get(text, f"input_player1_{ra}")) for f, (_, ra, _) in FUNCTIONS.items()}
    hotkey = _KEY_TO_BUTTON.get(_ra_get(text, "input_enable_hotkey"))
    combos = {name: _KEY_TO_BUTTON.get(_ra_get(text, key)) for name, key in
              (("quit", "input_exit_emulator"), ("menu", "input_menu_toggle"),
               ("save", "input_save_state"), ("load", "input_load_state"))}
    return mapping, hotkey, combos


def write_es_keyboard(path, mapping):
    """Point EmulationStation's keyboard inputs at the chosen buttons; other inputs untouched."""
    import xml.etree.ElementTree as ET
    tree = ET.parse(path)
    kb = tree.getroot().find("inputConfig[@type='keyboard']")
    if kb is None:
        raise ValueError("es_input.cfg has no keyboard section")
    for func, button in mapping.items():
        es_name = FUNCTIONS[func][2]
        el = kb.find(f"input[@name='{es_name}']")
        if el is None:
            el = ET.SubElement(kb, "input", name=es_name)
        el.set("type", "key")
        el.set("id", str(BUTTONS[button][2]))
        el.set("value", "1")
    ET.indent(tree, "  ")
    tmp = path.with_suffix(".tmp")
    tree.write(tmp, encoding="unicode", xml_declaration=True)
    os.replace(tmp, path)


def map_error(mapping):
    """Why a button map can't be used, or None: every job needs its own known button."""
    if not isinstance(mapping, dict) or set(mapping) != set(FUNCTIONS) or not all(b in BUTTONS for b in mapping.values()):
        return "give a button for each of " + ", ".join(FUNCTIONS)
    used = list(mapping.values())
    dupes = sorted({BUTTONS[b][0] for b in used if used.count(b) > 1})
    return "each button can do one thing; used twice: " + ", ".join(dupes) if dupes else None


#: the layout RetroPie's Picade setup ships with
DEFAULT_PROFILE = {"a": "button2", "b": "button5", "x": "button1", "y": "button4",
                   "l": "escape", "r": "enter", "start": "button3", "select": "button6"}
PROFILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _()+-]{0,39}$")


def _profiles_file():
    return _state_file.parent / "button-profiles.yaml"


def load_profiles():
    try:
        data = yaml.safe_load(_profiles_file().read_text()) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    return {k: v for k, v in data.items() if isinstance(k, str) and PROFILE_NAME.match(k) and not map_error(v)}


@bp.get("/api/picade/buttons/profiles")
def api_profiles():
    saved = load_profiles()
    return jsonify(profiles=[{"name": "Picade default", "map": DEFAULT_PROFILE, "builtin": True}]
                   + [{"name": k, "map": v, "builtin": False} for k, v in sorted(saved.items(), key=lambda kv: kv[0].lower())])


@bp.post("/api/picade/buttons/profiles")
def api_profiles_save():
    body = request.get_json(force=True) or {}
    name, mapping = str(body.get("name", "")).strip(), body.get("map")
    if not PROFILE_NAME.match(name) or name.lower() == "picade default":
        return jsonify(ok=False, error="name: up to 40 letters, numbers, spaces and _ ( ) + -, not 'Picade default'"), 400
    err = map_error(mapping)
    if err:
        return jsonify(ok=False, error=err), 400
    profiles = load_profiles()
    if len(profiles) >= 50 and name not in profiles:
        return jsonify(ok=False, error="50 profiles is the limit; delete one first"), 400
    profiles[name] = mapping
    tmp = _profiles_file().with_suffix(".tmp")
    tmp.write_text("# Picade button profiles: written by the admin page\n" + yaml.safe_dump(profiles, sort_keys=True))
    os.replace(tmp, _profiles_file())
    return jsonify(ok=True)


@bp.delete("/api/picade/buttons/profiles/<name>")
def api_profiles_delete(name):
    profiles = load_profiles()
    if name not in profiles:
        abort(404)
    del profiles[name]
    tmp = _profiles_file().with_suffix(".tmp")
    tmp.write_text("# Picade button profiles: written by the admin page\n" + yaml.safe_dump(profiles, sort_keys=True))
    os.replace(tmp, _profiles_file())
    return jsonify(ok=True)


@bp.get("/api/picade/buttons")
def api_buttons():
    mapping, hotkey, combos = current_buttons()
    return jsonify(buttons=[{"id": k, "label": v[0]} for k, v in BUTTONS.items()],
                   functions=[{"id": k, "label": v[0], "button": mapping[k]} for k, v in FUNCTIONS.items()],
                   hotkey=hotkey, combos=combos)


@bp.post("/api/picade/buttons")
def api_buttons_set():
    mapping = (request.get_json(force=True) or {}).get("map") or {}
    err = map_error(mapping)
    if err:
        return jsonify(ok=False, error=err), 400
    if not RA_CFG.exists() or not ES_INPUT.exists():
        return jsonify(ok=False, error="RetroArch or EmulationStation config not found"), 409
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for f in (RA_CFG, ES_INPUT):                        # keep the previous mapping
        f.with_name(f.name + f".bak-{stamp}").write_bytes(f.read_bytes())
    text = RA_CFG.read_text()
    for func, button in mapping.items():
        text = _ra_set(text, f"input_player1_{FUNCTIONS[func][1]}", BUTTONS[button][1])
    tmp = RA_CFG.with_suffix(".tmp")
    tmp.write_text(text)
    os.replace(tmp, RA_CFG)
    write_es_keyboard(ES_INPUT, mapping)
    log.info("buttons remapped: %s", mapping)
    return jsonify(ok=True, backup=stamp)


# ── live button presses (to find which physical button is which) ──
# Reads the HAT's gpio_keys device (the web user is in the input group). Presses are only
# kept in memory, the last few, for the page to show.

GPIO_KEYS = Path(os.environ.get("PICADE_GPIO_KEYS", "/dev/input/by-path/platform-gpio_keys-event-kbd"))
#: Linux key codes the Picade HAT's overlay sends -> (id, label)
CODE_TO_BUTTON = {
    103: ("up", "Joystick up"), 108: ("down", "Joystick down"), 105: ("left", "Joystick left"),
    106: ("right", "Joystick right"), 116: ("power", "Power"),
    **{code: (b, BUTTONS[b][0]) for code, b in (
        (29, "button1"), (56, "button2"), (57, "button3"), (42, "button4"), (44, "button5"),
        (45, "button6"), (28, "enter"), (1, "escape"), (23, "coin"), (24, "start"))},
}
EVENT = "llHHi"                 # struct input_event: time (2 longs), type, code, value
EVENT_SIZE = __import__("struct").calcsize(EVENT)
_presses = []                   # [{seq, id, label, at}], newest last, at most 20
_press_seq = 0


def key_presses(data):
    """The key codes pressed (not released or repeated) in a block of input_event records."""
    import struct
    out = []
    for i in range(0, len(data) - EVENT_SIZE + 1, EVENT_SIZE):
        _, _, etype, code, value = struct.unpack_from(EVENT, data, i)
        if etype == 1 and value == 1:            # EV_KEY, pressed
            out.append(code)
    return out


def record_press(code):
    global _press_seq
    btn = CODE_TO_BUTTON.get(code)
    if not btn:
        return
    _press_seq += 1
    _presses.append({"seq": _press_seq, "id": btn[0], "label": btn[1], "at": time.time()})
    del _presses[:-20]


def _watch_buttons():
    while True:
        try:
            with open(GPIO_KEYS, "rb", buffering=0) as dev:
                while chunk := dev.read(EVENT_SIZE * 16):
                    for code in key_presses(chunk):
                        record_press(code)
        except OSError as e:
            log.info("button watch: %s (retrying in 30 s)", e)
        time.sleep(30)


def start_button_watch():
    threading.Thread(target=_watch_buttons, name="picade-buttons", daemon=True).start()


@bp.get("/api/picade/buttons/live")
def api_buttons_live():
    try:
        after = int(request.args.get("after", 0))
    except ValueError:
        after = 0
    return jsonify(seq=_press_seq, presses=[p for p in _presses if p["seq"] > after],
                   watching=GPIO_KEYS.exists())


# ── physical layout (learned by pressing each position once) ──
# Pimoroni's guide: joystick left, six action buttons in colour pairs (blue left, yellow middle,
# pink right), black buttons in the front and sides. Which input each one is wired to differs per
# build, so the page asks you to press each position and stores the answer here.

#: positions on the cabinet, in the order the page asks for them
LAYOUT_SLOTS = {
    "blue-top": "top blue button", "blue-bottom": "bottom blue button",
    "yellow-top": "top yellow button", "yellow-bottom": "bottom yellow button",
    "pink-top": "top pink button", "pink-bottom": "bottom pink button",
    "front-left": "left black button on the front", "front-right": "right black button on the front",
    "side-left": "black button on the left side", "side-right": "black button on the right side",
}


def _layout_file():
    return _state_file.parent / "button-layout.yaml"


def load_layout():
    try:
        data = yaml.safe_load(_layout_file().read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return {k: v for k, v in data.items() if k in LAYOUT_SLOTS and v in BUTTONS}


@bp.get("/api/picade/buttons/layout")
def api_layout():
    return jsonify(slots=[{"id": k, "ask": v} for k, v in LAYOUT_SLOTS.items()], layout=load_layout())


@bp.post("/api/picade/buttons/layout")
def api_layout_save():
    layout = (request.get_json(force=True) or {}).get("layout")
    if not isinstance(layout, dict) or not all(k in LAYOUT_SLOTS and v in BUTTONS for k, v in layout.items()):
        return jsonify(ok=False, error="layout maps cabinet positions to Picade inputs"), 400
    if len(set(layout.values())) != len(layout):
        return jsonify(ok=False, error="two positions can't be the same input; learn the layout again"), 400
    tmp = _layout_file().with_suffix(".tmp")
    tmp.write_text("# Picade button positions: learned on the admin page\n" + yaml.safe_dump(layout, sort_keys=True))
    os.replace(tmp, _layout_file())
    return jsonify(ok=True)


# ── scraping: EmulationStation's own scraper settings, and Skyscraper runs ──
# EmulationStation scrapes from its menu only (ScreenScraper or TheGamesDB, anonymous); the
# page sets its options. Skyscraper (RetroPie's command-line scraper) can be run from here
# with more sources; it caches what it finds, then writes EmulationStation's game lists.

ES_SETTINGS = Path(os.environ.get("PICADE_ES_SETTINGS", Path.home() / ".emulationstation" / "es_settings.cfg"))
SKY_HOME = Path(os.environ.get("PICADE_SKYSCRAPER_HOME", Path.home() / ".skyscraper"))
SKY_BINS = ("/opt/retropie/supplementary/skyscraper/Skyscraper", "/usr/local/bin/Skyscraper")
ES_SOURCES = ("ScreenScraper", "TheGamesDB")
#: Skyscraper sources: id -> (label, what its login is, whether one is required)
SKY_SOURCES = {
    "screenscraper": ("ScreenScraper", "user:password (optional; a free account raises the limits)", False),
    "thegamesdb": ("TheGamesDB", "", False),
    "arcadedb": ("ArcadeDB (arcade only)", "", False),
    "openretro": ("OpenRetro (Amiga)", "", False),
    "worldofspectrum": ("World of Spectrum (ZX Spectrum)", "", False),
    "mobygames": ("MobyGames", "API key", True),
    "igdb": ("IGDB", "Twitch client ID:client secret", True),
}
_scrape = {"state": "idle", "step": "", "started": None, "error": None, "proc": None}
SCRAPE_LOG = None           # set lazily: SKY_HOME / "picadmin-scrape.log"


def _es_get(text, kind, name):
    m = re.search(rf'<{kind} name="{re.escape(name)}" value="([^"]*)" />', text)
    return m.group(1) if m else None


def _es_set(text, kind, name, value):
    """es_settings.cfg is a list of elements with no root, so edit it as text, one line per setting."""
    line = f'<{kind} name="{name}" value="{value}" />'
    pat = rf'<{kind} name="{re.escape(name)}" value="[^"]*" />'
    return re.sub(pat, line, text, count=1) if re.search(pat, text) else text.rstrip("\n") + "\n" + line + "\n"


@bp.get("/api/picade/scraper/es")
def api_scraper_es():
    text = ES_SETTINGS.read_text() if ES_SETTINGS.exists() else ""
    return jsonify(sources=list(ES_SOURCES), source=_es_get(text, "string", "Scraper") or "ScreenScraper",
                   ratings=_es_get(text, "bool", "ScrapeRatings") != "false",
                   width=int(_es_get(text, "int", "ScraperResizeWidth") or 400),
                   height=int(_es_get(text, "int", "ScraperResizeHeight") or 0))


@bp.post("/api/picade/scraper/es")
def api_scraper_es_set():
    body = request.get_json(force=True) or {}
    try:
        source, ratings = body["source"], bool(body["ratings"])
        width, height = int(body["width"]), int(body["height"])
    except (KeyError, TypeError, ValueError):
        return jsonify(ok=False, error="give source, ratings, width and height"), 400
    if source not in ES_SOURCES or not (0 <= width <= 2000 and 0 <= height <= 2000):
        return jsonify(ok=False, error="source is ScreenScraper or TheGamesDB; sizes are 0 to 2000 (0 = keep the ratio)"), 400
    if not ES_SETTINGS.exists():
        return jsonify(ok=False, error="EmulationStation settings not found"), 409
    text = ES_SETTINGS.read_text()
    text = _es_set(text, "string", "Scraper", source)
    text = _es_set(text, "bool", "ScrapeRatings", "true" if ratings else "false")
    text = _es_set(text, "int", "ScraperResizeWidth", str(width))
    text = _es_set(text, "int", "ScraperResizeHeight", str(height))
    tmp = ES_SETTINGS.with_suffix(".tmp")
    tmp.write_text(text)
    os.replace(tmp, ES_SETTINGS)
    return jsonify(ok=True)


# Skyscraper's config.ini: one [source] section per login, userCreds="..."

def _sky_bin():
    return next((b for b in SKY_BINS if Path(b).exists()), None)


def _sky_ini():
    return SKY_HOME / "config.ini"


def sky_creds():
    """Which sources have a login saved (never the values)."""
    try:
        text = _sky_ini().read_text()
    except OSError:
        return set()
    found, section = set(), None
    for line in text.splitlines():
        m = re.match(r"^\[([a-z]+)\]\s*$", line.strip())
        if m:
            section = m.group(1)
        elif section and re.match(r'^userCreds\s*=\s*"[^"]+"', line.strip()):
            found.add(section)
    return found


def set_sky_cred(source, value):
    """Set or clear [source] userCreds in Skyscraper's config.ini, leaving the rest as it is."""
    SKY_HOME.mkdir(parents=True, exist_ok=True)
    ini = _sky_ini()
    text = ini.read_text() if ini.exists() else ""
    lines, out, section, done = text.splitlines(), [], None, False
    for line in lines:
        m = re.match(r"^\[([a-z]+)\]\s*$", line.strip())
        if m:
            if section == source and not done and value:
                out.append(f'userCreds="{value}"')
                done = True
            section = m.group(1)
        if section == source and re.match(r"^userCreds\s*=", line.strip()):
            if value and not done:
                out.append(f'userCreds="{value}"')
                done = True
            continue
        out.append(line)
    if value and not done:
        if section != source:
            out += ["", f"[{source}]"]
        out.append(f'userCreds="{value}"')
    tmp = ini.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(out).strip("\n") + "\n")
    os.replace(tmp, ini)


@bp.get("/api/picade/scraper")
def api_scraper():
    saved = sky_creds()
    job = {k: v for k, v in _scrape.items() if k != "proc"}
    return jsonify(installed=bool(_sky_bin()),
                   sources=[{"id": k, "label": v[0], "login": v[1], "required": v[2], "saved": k in saved}
                            for k, v in SKY_SOURCES.items()],
                   systems=[s for s in list_systems() if s["count"]], job=job)


@bp.post("/api/picade/scraper/login")
def api_scraper_login():
    body = request.get_json(force=True) or {}
    source, value = body.get("source"), str(body.get("value", "")).strip()
    if source not in SKY_SOURCES or not SKY_SOURCES[source][1]:
        return jsonify(ok=False, error="that source takes no login"), 400
    if value and (len(value) > 300 or re.search(r'["\x00-\x1f]', value)):
        return jsonify(ok=False, error="the login can't contain quotes or control characters"), 400
    set_sky_cred(source, value)
    return jsonify(ok=True, saved=bool(value))


@bp.post("/api/picade/scraper/install")
def api_scraper_install():
    code, out = _run(["sudo", "-n", _maint, "install-skyscraper"], timeout=60)
    return jsonify(ok=code == 0, output=out), (200 if code == 0 else 500)


def _scrape_run(systems, sources, log_path):
    sky = _sky_bin()
    try:
        with open(log_path, "w") as logf:
            for i, system in enumerate(systems, 1):
                for src in sources:
                    if _scrape["state"] == "cancelled":
                        return
                    _scrape["step"] = f"{system} ({i} of {len(systems)}): gathering from {SKY_SOURCES[src][0]}"
                    logf.write(f"\n== {system}: {src}\n")
                    logf.flush()
                    p = subprocess.Popen([sky, "-p", system, "-s", src, "--flags", "unattend"],
                                         stdout=logf, stderr=subprocess.STDOUT)
                    _scrape["proc"] = p
                    p.wait()
                if _scrape["state"] == "cancelled":
                    return
                _scrape["step"] = f"{system} ({i} of {len(systems)}): writing the game list"
                logf.write(f"\n== {system}: game list\n")
                logf.flush()
                p = subprocess.Popen([sky, "-p", system, "--flags", "unattend"], stdout=logf, stderr=subprocess.STDOUT)
                _scrape["proc"] = p
                p.wait()
        if es_running():                     # pick up the new game lists
            Path("/tmp/es-restart").touch()
            _run(["pkill", "-f", f"^{ES_BIN}"])
        _scrape.update(state="done", step=f"Finished {len(systems)} system(s)")
    except Exception as e:  # noqa: BLE001 - shown on the page
        _scrape.update(state="failed", error=str(e), step="")
    finally:
        _scrape["proc"] = None


@bp.post("/api/picade/scraper/run")
def api_scraper_run():
    body = request.get_json(force=True) or {}
    systems, sources = body.get("systems") or [], body.get("sources") or []
    have = {s["system"] for s in list_systems()}
    if not systems or not set(systems) <= have or not sources or not set(sources) <= set(SKY_SOURCES):
        return jsonify(ok=False, error="pick at least one system and one source"), 400
    missing = [SKY_SOURCES[s][0] for s in sources if SKY_SOURCES[s][2] and s not in sky_creds()]
    if missing:
        return jsonify(ok=False, error="these need a login first: " + ", ".join(missing)), 400
    if not _sky_bin():
        return jsonify(ok=False, error="Skyscraper isn't installed yet"), 409
    with _lock:
        if _scrape["state"] == "running":
            return jsonify(ok=False, error="a scrape is already running"), 409
        _scrape.update(state="running", step="Starting", started=int(time.time()), error=None)
    SKY_HOME.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_scrape_run, args=(systems, sources, SKY_HOME / "picadmin-scrape.log"), daemon=True).start()
    return jsonify(ok=True)


@bp.post("/api/picade/scraper/cancel")
def api_scraper_cancel():
    if _scrape["state"] != "running":
        return jsonify(ok=False, error="nothing is running"), 409
    _scrape.update(state="cancelled", step="Cancelled")
    p = _scrape.get("proc")
    if p and p.poll() is None:
        p.terminate()
    return jsonify(ok=True)


@bp.get("/api/picade/scraper/log")
def api_scraper_log():
    try:
        lines = (SKY_HOME / "picadmin-scrape.log").read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    return jsonify(text="\n".join(lines[-60:]), job={k: v for k, v in _scrape.items() if k != "proc"})


# ── RomM: send a whole platform (missing games only, one at a time) ──

_queue = []                 # rom ids waiting, in order
_queue_lock = threading.Lock()
_queue_worker = None
DISK_MARGIN = 2 * 1024**3   # keep 2 GB free on the Picade


def platform_missing(pid):
    """Every game of a RomM platform that the Picade can take and doesn't have yet."""
    out, offset, total = [], 0, None
    while total is None or offset < total:
        q = urllib.parse.urlencode({"platform_ids": pid, "order_by": "name", "limit": 100, "offset": offset, "with_total": "true"})
        with romm_get(f"/api/roms?{q}") as r:
            page = json.load(r)
        items = page.get("items", [])
        total = page.get("total", len(items))
        if not items:
            break
        offset += len(items)
        for it in items:
            system = retropie_system(it.get("platform_fs_slug") or it.get("platform_slug"))
            name = safe_name(it.get("fs_name"))
            if system and name and not (ROMS / system / name).exists():
                out.append({"id": it["id"], "bytes": it.get("fs_size_bytes") or 0, "name": name, "system": system})
    return out


@bp.get("/api/picade/romm/platform-summary")
def api_romm_platform_summary():
    try:
        pid = int(request.args.get("platform", ""))
    except ValueError:
        return jsonify(ok=False, error="platform must be a number"), 400
    try:
        missing = platform_missing(pid)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return jsonify(ok=False, error=f"RomM: {e}"), 502
    free = __import__("shutil").disk_usage(ROMS).free
    need = sum(m["bytes"] for m in missing)
    return jsonify(missing=len(missing), bytes=need, free=free, fits=need <= free - DISK_MARGIN)


def _work_queue():
    global _queue_worker
    while True:
        with _queue_lock:
            if not _queue:
                _queue_worker = None
                return
            rom_id = _queue.pop(0)
        if _jobs.get(rom_id, {}).get("state") == "queued":
            _jobs[rom_id]["state"] = "starting"
            _send(rom_id)


@bp.post("/api/picade/romm/send-platform")
def api_romm_send_platform():
    global _queue_worker
    try:
        pid = int((request.get_json(force=True) or {}).get("platform"))
    except (TypeError, ValueError):
        return jsonify(ok=False, error="platform must be a number"), 400
    if not romm_conn():
        return jsonify(ok=False, error="RomM isn't connected"), 409
    try:
        missing = platform_missing(pid)
    except (urllib.error.URLError, OSError, ValueError) as e:
        return jsonify(ok=False, error=f"RomM: {e}"), 502
    need, free = sum(m["bytes"] for m in missing), __import__("shutil").disk_usage(ROMS).free
    if need > free - DISK_MARGIN:
        return jsonify(ok=False, error=f"not enough space: needs {need // 1024**2} MB, {max(0, free - DISK_MARGIN) // 1024**2} MB free (keeping 2 GB spare)"), 409
    added = 0
    with _queue_lock:
        for m in missing:
            if _jobs.get(m["id"], {}).get("state") in ("queued", "starting", "downloading"):
                continue
            _jobs[m["id"]] = {"state": "queued", "done": 0, "total": m["bytes"], "error": None, "name": m["name"], "system": m["system"]}
            _queue.append(m["id"])
            added += 1
        if _queue and _queue_worker is None:
            _queue_worker = threading.Thread(target=_work_queue, name="romm-queue", daemon=True)
            _queue_worker.start()
    return jsonify(ok=True, queued=added, bytes=need)


@bp.post("/api/picade/romm/stop-queue")
def api_romm_stop_queue():
    with _queue_lock:
        stopped = len(_queue)
        for rom_id in _queue:
            if _jobs.get(rom_id, {}).get("state") == "queued":
                _jobs[rom_id]["state"] = "cancelled"
        _queue.clear()
    return jsonify(ok=True, stopped=stopped)


# ── page layout (card order and width, set with Edit layout on the page) ──

PAGE_CARDS = ("roms", "sound", "btn", "es", "romm", "scr", "m")


def _page_layout_file():
    return _state_file.parent / "page-layout.yaml"


@bp.get("/api/picade/page-layout")
def api_page_layout():
    try:
        data = yaml.safe_load(_page_layout_file().read_text()) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    return jsonify(layout=data if layout_error(data) is None else None)


def layout_error(data):
    if not isinstance(data, dict):
        return "layout must be an object"
    order, wide = data.get("order"), data.get("wide", [])
    if not isinstance(order, list) or sorted(order) != sorted(PAGE_CARDS):
        return "order must list each card once: " + ", ".join(PAGE_CARDS)
    if not isinstance(wide, list) or not set(wide) <= set(PAGE_CARDS):
        return "wide must be a list of cards"
    return None


@bp.post("/api/picade/page-layout")
def api_page_layout_save():
    data = (request.get_json(force=True) or {}).get("layout")
    if data is None:                                   # reset to the page's default
        _page_layout_file().unlink(missing_ok=True)
        return jsonify(ok=True, layout=None)
    err = layout_error(data)
    if err:
        return jsonify(ok=False, error=err), 400
    clean = {"order": list(data["order"]), "wide": sorted(set(data.get("wide", [])))}
    tmp = _page_layout_file().with_suffix(".tmp")
    tmp.write_text("# Picade page layout: written by Edit layout on the page\n" + yaml.safe_dump(clean, sort_keys=False))
    os.replace(tmp, _page_layout_file())
    return jsonify(ok=True, layout=clean)
