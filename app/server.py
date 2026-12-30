"""picadmin web service: the Picade's admin page and its JSON API."""
import functools
import hashlib
import hmac
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, Response, abort, jsonify, redirect, request, send_from_directory
from werkzeug.security import check_password_hash

import picade

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
CONFIG = Path(os.environ.get("PICADMIN_CONFIG", ROOT / "config"))
STATIC = BASE / "static"
PASSWORD_FILE = CONFIG / ".admin_password"
TOKENS_FILE = CONFIG / ".api_tokens"
MAINT = os.environ.get("PICADMIN_MAINT", "/usr/local/sbin/picadmin-maint")
VERSION = (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else "dev"
REALM = {"WWW-Authenticate": 'Basic realm="picadmin"'}

log = logging.getLogger("picadmin")
app = Flask(__name__, static_folder=None)


# ── auth ─────────────────────────────────────────────────

def is_local():
    return request.remote_addr in ("127.0.0.1", "::1")


#: after this many different wrong passwords in a minute, an address has to wait
WRONG_TRIES, WRONG_WINDOW_S = 10, 60
_wrong = {}                 # (address, hash of the wrong password) -> when; in memory only
_wrong_lock = threading.Lock()


def paused(address):
    """Whether this address has guessed too often. The same wrong password counts once, so an open
    page still sending an old password can't lock its owner out."""
    now = time.monotonic()
    with _wrong_lock:
        for key in [k for k, at in _wrong.items() if now - at >= WRONG_WINDOW_S]:
            del _wrong[key]
        return sum(a == address for a, _ in _wrong) >= WRONG_TRIES


def authorised():
    if not PASSWORD_FILE.exists():
        return True             # no password set yet; the page shows a warning
    auth = request.authorization
    if not auth or auth.username != "admin":
        return False
    if paused(request.remote_addr):
        abort(429, "Too many wrong passwords. Wait a minute, then try again.")
    password = auth.password or ""
    if check_password_hash(PASSWORD_FILE.read_text().strip(), password):
        return True
    with _wrong_lock:
        _wrong.setdefault((request.remote_addr, hash(password)), time.monotonic())
    return False


#: what a "control" token may do here: these actions (never maintenance), and the volume
CONTROL_ACTIONS = {"screen-on", "screen-off"}


def token_scopes():
    """Scopes of the Bearer token on this request (``config/.api_tokens``, written by
    picadmin-token: one ``name scope,scope sha256`` per line), or an empty set."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer ") or not TOKENS_FILE.exists():
        return set()
    digest = hashlib.sha256(header[7:].strip().encode()).hexdigest()
    for line in TOKENS_FILE.read_text().splitlines():
        parts = line.split()
        if len(parts) == 3 and hmac.compare_digest(parts[2], digest):
            return set(parts[1].split(","))
    return set()


def admin():
    """The admin login (or a local caller), as opposed to a machine token."""
    return is_local() or authorised()


def need_auth(scope=None):
    """The admin login, or (for routes with a scope) a machine token allowed that scope."""
    def deco(fn):
        @functools.wraps(fn)
        def inner(*a, **kw):
            if (scope and scope in token_scopes()) or authorised():
                return fn(*a, **kw)
            return Response("Login required", 401, REALM)
        return inner
    return deco


@app.before_request
def same_site_only():
    """Refuse a browser's cross-site POST, PUT or DELETE, so another web page can't use the admin
    login the browser remembers. Browsers send Origin on those requests; machine tokens don't."""
    origin = request.headers.get("Origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin and urlsplit(origin).netloc != request.host:
        abort(403, "cross-site request refused")


picade.init(CONFIG, MAINT, admin, token_scopes)
app.register_blueprint(picade.bp)


# ── pages and static ─────────────────────────────────────

@app.get("/")
def root():
    return redirect("/admin")


@app.get("/admin")
@need_auth()
def admin_page():
    return send_from_directory(STATIC, "admin.html")


@app.get("/static/<path:name>")
@need_auth()
def static_files(name):
    return send_from_directory(STATIC, name)


@app.get("/api/config")
@need_auth()
def api_config():
    return jsonify(password_set=PASSWORD_FILE.exists())


# ── maintenance ──────────────────────────────────────────

def _read(path, default=""):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return default


def _ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "unknown"


def _run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"error: {e}"


def system_status():
    disk = shutil.disk_usage("/")
    temp = _read("/sys/class/thermal/thermal_zone0/temp")
    return {
        "hostname": socket.gethostname(),
        "ip": _ip(),
        "model": _read("/proc/device-tree/model").replace("\x00", "") or "unknown",
        "uptime": float(_read("/proc/uptime", "0").split()[0]),
        "load": os.getloadavg(),
        "cpu_temp": round(int(temp) / 1000, 1) if temp.isdigit() else None,
        "disk_total": disk.total, "disk_used": disk.used,
        "throttled": _run(["vcgencmd", "get_throttled"]) if shutil.which("vcgencmd") else "n/a",
        "app_version": VERSION,
    }


@app.get("/api/status")
@need_auth(scope="status")
def api_status():
    return jsonify(system_status())


ACTIONS = {"restart-web", "reboot", "shutdown", "update-app", "screen-on", "screen-off"}


@app.post("/api/action")
@need_auth(scope="control")
def api_action():
    action = (request.get_json(force=True) or {}).get("action")
    if not admin() and action not in CONTROL_ACTIONS:
        return jsonify(ok=False, error="a control token may only use " + ", ".join(sorted(CONTROL_ACTIONS))), 403
    if action not in ACTIONS:
        abort(400, "unknown action")
    # Privileged steps go through a single root-owned helper allowed in sudoers.
    try:
        r = subprocess.run(["sudo", "-n", MAINT, action], capture_output=True, text=True, timeout=120)
        return jsonify(ok=r.returncode == 0, output=(r.stdout + r.stderr).strip())
    except subprocess.TimeoutExpired:
        return jsonify(ok=True, output="Started; still running in the background.")
    except OSError as e:
        return jsonify(ok=False, output=str(e)), 500


@app.get("/api/logs")
@need_auth()
def api_logs():
    unit = request.args.get("unit", "web")
    if unit not in ("web", "update"):
        abort(400)
    return jsonify(unit=unit, text=_run(["sudo", "-n", MAINT, "logs", unit], timeout=15))


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    picade.start_button_watch()
    from waitress import serve
    port = int(os.environ.get("PICADMIN_PORT", "8080"))
    log.info("picadmin %s on port %s, config in %s", VERSION, port, CONFIG)
    # ROM uploads (disc images) can be several GB
    serve(app, host="0.0.0.0", port=port, threads=8, max_request_body_size=8 * 1024**3)


if __name__ == "__main__":
    main()
