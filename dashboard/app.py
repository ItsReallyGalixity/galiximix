"""
Galiximix Bot Dashboard — Flask web interface for bot configuration.
Requires environment variables:
  DISCORD_TOKEN           (existing bot token)
  DISCORD_CLIENT_ID       (OAuth2 app client ID)
  DISCORD_CLIENT_SECRET   (OAuth2 app client secret)
  DISCORD_REDIRECT_URI    (e.g. http://yourserver:5000/callback)
  DASHBOARD_SECRET_KEY    (random string for session encryption)
"""

import os
import json
import time
import base64
import hashlib
import secrets
from pathlib import Path
from functools import wraps

import requests
from cryptography.fernet import Fernet, InvalidToken
from flask import (
    Flask, session, redirect, request,
    render_template, jsonify, url_for, flash
)
from dotenv import load_dotenv
from werkzeug.middleware.proxy_fix import ProxyFix

load_dotenv(Path(__file__).parent.parent / ".env")

# ── App setup ─────────────────────────────────────────────────────────────────

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
app.secret_key = os.getenv("DASHBOARD_SECRET_KEY", secrets.token_hex(32))
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Derive a stable Fernet key from the secret key so tokens survive restarts
# as long as DASHBOARD_SECRET_KEY is set in the environment.
_raw = app.secret_key if isinstance(app.secret_key, bytes) else app.secret_key.encode()
_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(_raw).digest()))

def _encrypt_token(token: str) -> str:
    return _fernet.encrypt(token.encode()).decode()

def _decrypt_token(encrypted: str) -> str:
    try:
        return _fernet.decrypt(encrypted.encode()).decode()
    except (InvalidToken, Exception):
        return ""
app.config["SESSION_COOKIE_SECURE"] = True
app.config["SESSION_COOKIE_HTTPONLY"] = True

# ── Constants ─────────────────────────────────────────────────────────────────

DISCORD_API = "https://discord.com/api/v10"
CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI", "http://localhost:5000/callback")
BOT_TOKEN = os.getenv("DISCORD_TOKEN", "")

_owner_ids_env = os.getenv("DASHBOARD_OWNER_IDS", "")
BOT_OWNER_IDS: set[int] = (
    {int(x.strip()) for x in _owner_ids_env.split(",") if x.strip().isdigit()}
    if _owner_ids_env
    else {1482252830407528502, 1511833091717464176}
)

SCOPES = "identify guilds"

BASE = Path(__file__).parent.parent   # /root/ubuntu ver
SERVERS_DIR = BASE / "Servers"
GLOBAL_DIR = BASE / "Global"
MODULES_DIR = BASE / "modules"

MANAGE_GUILD = 0x20
ADMINISTRATOR = 0x8

# Simple in-memory cache {key: (data, expires_at)}
_cache: dict = {}

# ── Helpers ───────────────────────────────────────────────────────────────────

def _cache_get(key):
    entry = _cache.get(key)
    if entry and time.time() < entry[1]:
        return entry[0]
    return None

def _cache_set(key, value, ttl=300):
    _cache[key] = (value, time.time() + ttl)

def _bot_headers():
    return {"Authorization": f"Bot {BOT_TOKEN}"}

def _user_headers(token):
    return {"Authorization": f"Bearer {token}"}

def _get_bot_guild_ids() -> set:
    """Read live guild list written by the GuildSync bot module."""
    cached = _cache_get("bot_guilds")
    if cached is not None:
        return cached
    path = GLOBAL_DIR / "bot_guilds.json"
    ids = set()
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                ids = set(json.load(f).keys())
        except Exception:
            pass
    _cache_set("bot_guilds", ids, ttl=15)
    return ids

def _get_guild_channels(guild_id: str) -> list:
    cached = _cache_get(f"channels_{guild_id}")
    if cached is not None:
        return cached
    try:
        r = requests.get(
            f"{DISCORD_API}/guilds/{guild_id}/channels",
            headers=_bot_headers(), timeout=8
        )
        if r.ok:
            channels = sorted(r.json(), key=lambda c: c.get("position", 0))
            _cache_set(f"channels_{guild_id}", channels, ttl=60)
            return channels
    except Exception:
        pass
    return []

def _get_guild_roles(guild_id: str) -> list:
    cached = _cache_get(f"roles_{guild_id}")
    if cached is not None:
        return cached
    try:
        r = requests.get(
            f"{DISCORD_API}/guilds/{guild_id}/roles",
            headers=_bot_headers(), timeout=8
        )
        if r.ok:
            roles = sorted(r.json(), key=lambda r: r.get("position", 0), reverse=True)
            _cache_set(f"roles_{guild_id}", roles, ttl=60)
            return roles
    except Exception:
        pass
    return []

def _get_guild_info(guild_id: str) -> dict:
    cached = _cache_get(f"guild_{guild_id}")
    if cached is not None:
        return cached
    try:
        r = requests.get(
            f"{DISCORD_API}/guilds/{guild_id}",
            headers=_bot_headers(), timeout=8
        )
        if r.ok:
            data = r.json()
            _cache_set(f"guild_{guild_id}", data, ttl=120)
            return data
    except Exception:
        pass
    return {}

def _text_channels(guild_id: str) -> list:
    return [c for c in _get_guild_channels(guild_id) if c.get("type") == 0]

def _load_json(path: Path) -> dict:
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def _save_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def _ensure_server_dir(guild_id: str):
    (SERVERS_DIR / guild_id).mkdir(parents=True, exist_ok=True)

# ── Auth ──────────────────────────────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

def dev_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        if int(session["user"]["id"]) not in BOT_OWNER_IDS:
            return render_template("error.html", message="Access denied — dev only."), 403
        return f(*args, **kwargs)
    return decorated

def _guild_access_required(f):
    """Decorator that checks user is admin in the guild and bot is present."""
    @wraps(f)
    def decorated(guild_id, *args, **kwargs):
        if "user" not in session:
            return jsonify({"error": "unauthenticated"}), 401
        guilds = session.get("guilds", [])
        match = next((g for g in guilds if g["id"] == guild_id), None)
        if not match:
            return jsonify({"error": "no access"}), 403
        perms = int(match.get("permissions", 0))
        if not ((perms & MANAGE_GUILD) or (perms & ADMINISTRATOR)):
            if int(session["user"]["id"]) not in BOT_OWNER_IDS:
                return jsonify({"error": "insufficient permissions"}), 403
        return f(guild_id, *args, **kwargs)
    return decorated

# ── Pages ─────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    user = session.get("user")
    return render_template("index.html", user=user)

@app.route("/terms")
@app.route("/tos")
def terms():
    return render_template("tos.html")

@app.route("/login")
def login():
    state = secrets.token_urlsafe(16)
    session["oauth_state"] = state
    url = (
        f"https://discord.com/oauth2/authorize"
        f"?client_id={CLIENT_ID}"
        f"&redirect_uri={REDIRECT_URI}"
        f"&response_type=code"
        f"&scope={SCOPES.replace(' ', '%20')}"
        f"&state={state}"
    )
    return redirect(url)

@app.route("/callback")
def callback():
    if request.args.get("state") != session.pop("oauth_state", None):
        return render_template("error.html", message="Invalid OAuth state."), 400

    code = request.args.get("code")
    if not code:
        return render_template("error.html", message="No code returned from Discord."), 400

    # Exchange code for token
    token_resp = requests.post(
        f"{DISCORD_API}/oauth2/token",
        data={
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=10,
    )
    if not token_resp.ok:
        return render_template("error.html", message="Token exchange failed."), 400

    tokens = token_resp.json()
    access_token = tokens["access_token"]

    # Fetch user info
    user_resp = requests.get(
        f"{DISCORD_API}/users/@me",
        headers=_user_headers(access_token),
        timeout=8,
    )
    if not user_resp.ok:
        return render_template("error.html", message="Failed to fetch user info."), 400

    _u = user_resp.json()
    user = {
        "id": _u["id"],
        "username": _u.get("username", ""),
        "discriminator": _u.get("discriminator", "0"),
        "avatar": _u.get("avatar"),
        "global_name": _u.get("global_name") or _u.get("username", ""),
    }

    # Fetch guilds
    guilds_resp = requests.get(
        f"{DISCORD_API}/users/@me/guilds",
        headers=_user_headers(access_token),
        timeout=8,
    )
    all_guilds = guilds_resp.json() if guilds_resp.ok else []

    is_owner = int(user["id"]) in BOT_OWNER_IDS

    # Show guilds where user has Manage Server or Administrator permission.
    # Bot owners see all guilds unconditionally.
    # Strip guild objects down to only the fields we use to keep cookie size small.
    user_guilds = [
        {"id": g["id"], "name": g.get("name", ""), "icon": g.get("icon"), "permissions": g.get("permissions", 0)}
        for g in all_guilds
        if is_owner
        or (int(g.get("permissions", 0)) & MANAGE_GUILD)
        or (int(g.get("permissions", 0)) & ADMINISTRATOR)
    ]

    session["user"] = user
    session["guilds"] = user_guilds
    session["access_token"] = _encrypt_token(access_token)

    return redirect(url_for("dashboard"))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/dashboard")
@login_required
def dashboard():
    guilds = session.get("guilds", [])
    bot_guild_ids = _get_bot_guild_ids()
    return render_template(
        "dashboard.html",
        user=session["user"],
        guilds=guilds,
        client_id=CLIENT_ID,
        bot_guild_ids=bot_guild_ids,
    )

@app.route("/dashboard/<guild_id>")
@login_required
def server(guild_id):
    guilds = session.get("guilds", [])
    guild = next((g for g in guilds if g["id"] == guild_id), None)
    is_owner = int(session["user"]["id"]) in BOT_OWNER_IDS

    if not guild and not is_owner:
        return render_template("error.html", message="Server not found or no access."), 403

    if not guild:
        # Bot owner can see any guild
        guild = _get_guild_info(guild_id) or {"id": guild_id, "name": guild_id}

    channels = _text_channels(guild_id)
    roles = [r for r in _get_guild_roles(guild_id) if r["name"] != "@everyone"]
    all_channels = _get_guild_channels(guild_id)

    # Load all configs for this guild
    admin_cfg = _load_json(SERVERS_DIR / guild_id / "admin_config.json")
    greetings_cfg = _load_json(SERVERS_DIR / guild_id / "greetings_config.json")

    antinuke_all = _load_json(MODULES_DIR / "AntiNukeConfig.json")
    antinuke_cfg = antinuke_all.get("guilds", {}).get(guild_id, {})

    modmail_all = _load_json(MODULES_DIR / "ModMailConfig.json")
    modmail_cfg = modmail_all.get("guilds", {}).get(guild_id, {})

    leveling_all = _load_json(MODULES_DIR / "config" / "leveling_config.json")
    leveling_cfg = leveling_all.get("guilds", {}).get(guild_id, {})

    verif_all = _load_json(SERVERS_DIR / "verification_config.json")
    verif_cfg = verif_all.get(guild_id, {})

    selfroles_all = _load_json(MODULES_DIR / "SelfRolesConfig.json")
    selfroles_cfg = selfroles_all.get("guilds", {}).get(guild_id, {})

    gc_links = _load_json(GLOBAL_DIR / "globalchat_links.json")
    guild_gc_channels = [
        {"channel_id": cid, **info}
        for cid, info in gc_links.items()
        if info.get("guild_id") == guild_id
    ]

    # Logging config
    _log_defaults = {
        "enabled": True, "modlog": None, "messagelog": None, "vclog": None,
        "serverlog": None, "joinlog": None, "leavelog": None,
        "modlog_ignore_bots": True, "messagelog_ignore_bots": True,
        "categories": {
            "message_delete": True, "message_edit": True, "member_join": True,
            "member_leave": True, "member_update": True, "role_create": True,
            "role_delete": True, "role_update": True, "channel_create": True,
            "channel_delete": True, "channel_update": True, "voice_join": True,
            "voice_leave": True, "voice_move": True, "emoji_update": True,
            "sticker_update": True, "guild_update": True, "invite_create": True,
            "invite_delete": True, "ban": True, "unban": True,
        }
    }
    log_all = _load_json(MODULES_DIR / "LogConfig.json")
    logging_cfg = log_all.get("guilds", {}).get(guild_id, _log_defaults)
    logging_cfg.setdefault("categories", _log_defaults["categories"])

    # Prefix
    prefixes_data = _load_json(SERVERS_DIR / "prefixes.json")
    current_prefix = prefixes_data.get(guild_id, "!")

    # VCManager
    vcm_all = _load_json(SERVERS_DIR / "voicemaster_config.json")
    vcmanager_cfg = vcm_all.get(guild_id, {})

    # Server Tracker
    _tracker_defaults = {
        "members": {"channel_id": None, "format": "Members: {members}"},
        "boosters": {"channel_id": None, "format": "Boosters: {boosters}"},
        "online": {"channel_id": None, "format": "Online: {online}"},
        "bots": {"channel_id": None, "format": "Bots: {bots}"},
        "text": {"channel_id": None, "format": "Text: {text_channels}"},
        "voice": {"channel_id": None, "format": "Voice: {voice_channels}"},
    }
    tracker_all = _load_json(MODULES_DIR / "ServerTrackerConfig.json")
    tracker_cfg = tracker_all.get("guilds", {}).get(guild_id, {"stats": _tracker_defaults})

    # Social Notifier
    notif_all = _load_json(MODULES_DIR / "SocialNotifierConfig.json")
    notif_cfg = notif_all.get("guilds", {}).get(guild_id, {})

    return render_template(
        "server.html",
        user=session["user"],
        guild=guild,
        guilds=guilds,
        channels=channels,
        all_channels=all_channels,
        roles=roles,
        admin_cfg=admin_cfg,
        greetings_cfg=greetings_cfg,
        antinuke_cfg=antinuke_cfg,
        modmail_cfg=modmail_cfg,
        leveling_cfg=leveling_cfg,
        verif_cfg=verif_cfg,
        selfroles_cfg=selfroles_cfg,
        gc_channels=guild_gc_channels,
        logging_cfg=logging_cfg,
        current_prefix=current_prefix,
        vcmanager_cfg=vcmanager_cfg,
        tracker_cfg=tracker_cfg,
        notif_cfg=notif_cfg,
        is_owner=is_owner,
    )

@app.route("/dev")
@dev_required
def dev():
    # Bot stats
    bot_guilds = _get_bot_guild_ids()

    # Count total server dirs
    server_dirs = [d for d in SERVERS_DIR.iterdir() if d.is_dir() and d.name not in ("_legacy",)] if SERVERS_DIR.exists() else []

    # Bug reports
    bugs_raw = _load_json(MODULES_DIR / "BugReportsConfig.json")
    all_bugs = []
    for gid, gdata in bugs_raw.get("guilds", {}).items():
        for rep in gdata.get("reports", []):
            all_bugs.append({"guild_id": gid, **rep})

    # Loaded extensions (read from modules dir)
    extensions = [f.stem for f in (MODULES_DIR).glob("*.py") if f.stem != "__init__"]

    return render_template(
        "dev.html",
        user=session["user"],
        guild_count=len(bot_guilds),
        server_dir_count=len(server_dirs),
        bugs=all_bugs,
        extensions=extensions,
    )

# ── API — Admin config ────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/admin", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_admin(guild_id):
    path = SERVERS_DIR / guild_id / "admin_config.json"
    if request.method == "GET":
        return jsonify(_load_json(path))

    def _int_or_none(v):
        try: return int(v) if v else None
        except (ValueError, TypeError): return None

    def _int_list(lst):
        return [int(x) for x in (lst or []) if str(x).isdigit()]

    data = request.get_json(force=True)
    current = _load_json(path)
    current.update({
        "admin_roles":            _int_list(data.get("admin_roles", current.get("admin_roles", []))),
        "mod_roles":              _int_list(data.get("mod_roles",   current.get("mod_roles", []))),
        "log_channel":            _int_or_none(data.get("log_channel",            current.get("log_channel"))),
        "shadowban_text_channel": _int_or_none(data.get("shadowban_text_channel", current.get("shadowban_text_channel"))),
        "shadowban_voice_channel":_int_or_none(data.get("shadowban_voice_channel",current.get("shadowban_voice_channel"))),
    })
    _ensure_server_dir(guild_id)
    _save_json(path, current)
    return jsonify({"ok": True})

# ── API — Greetings ───────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/greetings", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_greetings(guild_id):
    path = SERVERS_DIR / guild_id / "greetings_config.json"
    if request.method == "GET":
        return jsonify(_load_json(path))

    data = request.get_json(force=True)
    current = _load_json(path)

    def _int_or_none(v):
        try:
            return int(v) if v else None
        except (ValueError, TypeError):
            return None

    def _int_list(lst):
        return [int(x) for x in (lst or []) if str(x).strip().lstrip("-").isdigit()]

    # Merge welcome — preserve any bot-set fields not in the dashboard form
    wc_in = data.get("welcome", {})
    wc = current.setdefault("welcome", {})
    wc.update({
        "enabled":           bool(wc_in.get("enabled",           wc.get("enabled", False))),
        "channel":           _int_or_none(wc_in.get("channel"))  if "channel" in wc_in else wc.get("channel"),
        "dm_enabled":        bool(wc_in.get("dm_enabled",        wc.get("dm_enabled", False))),
        "embed_title":       wc_in.get("embed_title",       wc.get("embed_title",       "Welcome!")),
        "embed_description": wc_in.get("embed_description", wc.get("embed_description", "{user.mention} just joined the server!")),
        "embed_footer":      wc_in.get("embed_footer",      wc.get("embed_footer",      "Member #{member.count}")),
        "embed_color":       wc_in.get("embed_color",       wc.get("embed_color",       "#5865F2")),
        "auto_roles":        _int_list(wc_in.get("auto_roles", wc.get("auto_roles", []))),
    })

    # Merge goodbye — preserve any bot-set fields not in the dashboard form
    gb_in = data.get("goodbye", {})
    gb = current.setdefault("goodbye", {})
    gb.update({
        "enabled":           bool(gb_in.get("enabled",           gb.get("enabled", False))),
        "channel":           _int_or_none(gb_in.get("channel"))  if "channel" in gb_in else gb.get("channel"),
        "embed_title":       gb_in.get("embed_title",       gb.get("embed_title",       "Goodbye!")),
        "embed_description": gb_in.get("embed_description", gb.get("embed_description", "{user.name} has left **{server.name}**")),
    })

    _ensure_server_dir(guild_id)
    _save_json(path, current)
    return jsonify({"ok": True})

# ── API — Anti-Nuke ───────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/antinuke", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_antinuke(guild_id):
    path = MODULES_DIR / "AntiNukeConfig.json"
    all_data = _load_json(path)
    guilds = all_data.get("guilds", {})

    if request.method == "GET":
        return jsonify(guilds.get(guild_id, {}))

    data = request.get_json(force=True)
    guilds[guild_id] = data
    all_data["guilds"] = guilds
    _save_json(path, all_data)
    return jsonify({"ok": True})

# ── API — Modmail ─────────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/modmail", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_modmail(guild_id):
    path = MODULES_DIR / "ModMailConfig.json"
    all_data = _load_json(path)
    guilds = all_data.get("guilds", {})

    if request.method == "GET":
        return jsonify(guilds.get(guild_id, {}))

    def _int_or_none(v):
        try:
            return int(v) if v else None
        except (ValueError, TypeError):
            return None

    data = request.get_json(force=True)
    current = guilds.get(guild_id, {})
    # Only update safe fields — preserve tickets and banned list
    current["modmail_channel"] = _int_or_none(data.get("modmail_channel"))
    if data.get("admin_role_id"):
        current["admin_role_id"] = _int_or_none(data.get("admin_role_id"))
    elif "admin_role_id" in data and not data["admin_role_id"]:
        current.pop("admin_role_id", None)
    current.setdefault("tickets", {})
    current.setdefault("banned", [])
    guilds[guild_id] = current
    all_data["guilds"] = guilds
    _save_json(path, all_data)
    return jsonify({"ok": True})

# ── API — Leveling ────────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/leveling", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_leveling(guild_id):
    path = MODULES_DIR / "config" / "leveling_config.json"
    all_data = _load_json(path)
    guilds = all_data.get("guilds", {})

    if request.method == "GET":
        return jsonify(guilds.get(guild_id, {}))

    data = request.get_json(force=True)
    current = guilds.get(guild_id, {})
    current.update({
        "xp_per_message": int(data.get("xp_per_message", current.get("xp_per_message", 15))),
        "max_xp_per_message": int(data.get("max_xp_per_message", current.get("max_xp_per_message", 25))),
        "xp_cooldown_seconds": int(data.get("xp_cooldown_seconds", current.get("xp_cooldown_seconds", 60))),
        "levelup_announce": bool(data.get("levelup_announce", current.get("levelup_announce", True))),
        "levelup_channel": data.get("levelup_channel", current.get("levelup_channel")),
        "levelup_dm": bool(data.get("levelup_dm", current.get("levelup_dm", False))),
    })
    guilds[guild_id] = current
    all_data["guilds"] = guilds
    _save_json(path, all_data)
    return jsonify({"ok": True})

# ── API — Verification ────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/verification", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_verification(guild_id):
    path = SERVERS_DIR / "verification_config.json"
    all_data = _load_json(path)

    if request.method == "GET":
        return jsonify(all_data.get(guild_id, {}))

    def _to_int(v):
        try:
            return int(v) if v else None
        except (ValueError, TypeError):
            return None

    def _to_int_or_keep(new_val, old_val):
        converted = _to_int(new_val)
        if converted is not None:
            return converted
        old_converted = _to_int(old_val)
        return old_converted if old_converted is not None else old_val

    data = request.get_json(force=True)
    current = all_data.get(guild_id, {})
    current.update({
        "verified_role_id":   _to_int_or_keep(data.get("verified_role_id"),   current.get("verified_role_id")),
        "unverified_role_id": _to_int_or_keep(data.get("unverified_role_id"), current.get("unverified_role_id")),
        "log_channel_id":     _to_int_or_keep(data.get("log_channel_id"),     current.get("log_channel_id")),
    })
    all_data[guild_id] = current
    _save_json(path, all_data)
    return jsonify({"ok": True})

# ── API — Global Chat ─────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/globalchat", methods=["GET"])
@login_required
@_guild_access_required
def api_globalchat(guild_id):
    gc = _load_json(GLOBAL_DIR / "globalchat_links.json")
    guild_links = {
        cid: info for cid, info in gc.items()
        if info.get("guild_id") == guild_id
    }
    return jsonify(guild_links)

# ── API — Channels / Roles (for dropdowns) ────────────────────────────────────

@app.route("/api/<guild_id>/channels")
@login_required
@_guild_access_required
def api_channels(guild_id):
    return jsonify(_get_guild_channels(guild_id))

@app.route("/api/<guild_id>/roles")
@login_required
@_guild_access_required
def api_roles(guild_id):
    return jsonify(_get_guild_roles(guild_id))

# ── API — Verification panel post ────────────────────────────────────────────

@app.route("/api/<guild_id>/verification/panel", methods=["POST"])
@login_required
@_guild_access_required
def api_verification_panel(guild_id):
    data = request.get_json(force=True)
    channel_id  = data.get("channel_id", "")
    title       = data.get("title", "🔐 Verify Here")
    description = data.get("description", "Click the button below to verify.")
    color_hex   = data.get("color", "#3498DB").lstrip("#")

    if not channel_id:
        return jsonify({"error": "channel_id is required"}), 400

    try:
        color_int = int(color_hex, 16)
    except ValueError:
        color_int = 0x3498DB

    payload = {
        "embeds": [{
            "title": title[:256],
            "description": description[:4096],
            "color": color_int,
        }],
        "components": [{
            "type": 1,
            "components": [{
                "type": 2,
                "style": 3,       # SUCCESS / green
                "label": "✅ Verify",
                "custom_id": "verify_button",
            }],
        }],
    }

    resp = requests.post(
        f"{DISCORD_API}/channels/{channel_id}/messages",
        headers=_bot_headers(),
        json=payload,
        timeout=10,
    )
    if resp.ok:
        return jsonify({"ok": True, "message_id": resp.json().get("id")})
    return jsonify({"error": f"Discord API error {resp.status_code}: {resp.text}"}), 502


# ── API — Self Roles ──────────────────────────────────────────────────────────

def _post_panel_to_discord(channel_id: str, panel_id: str, panel: dict) -> dict:
    """Post a self-role panel embed+components to a Discord channel via bot token."""
    embed = {
        "title": panel["title"],
        "description": panel.get("description", ""),
        "color": 0x7c3aed,
    }

    roles = panel.get("roles", [])

    if panel["type"] == "dropdown":
        options = [
            {
                "label": r["name"][:100],
                "value": str(r["id"]),
                **({"emoji": {"name": r["emoji"]}} if r.get("emoji") else {}),
            }
            for r in roles
        ]
        components = [{
            "type": 1,
            "components": [{
                "type": 3,
                "custom_id": f"selfrole_dropdown_{panel_id}",
                "placeholder": "🎭 Select your roles...",
                "min_values": 0,
                "max_values": max(1, len(options)),
                "options": options,
            }],
        }]
    else:
        buttons = [
            {
                "type": 2,
                "style": 1,
                "label": r["name"][:80],
                "custom_id": f"selfrole_button_{panel_id}_{r['id']}",
                **({"emoji": {"name": r["emoji"]}} if r.get("emoji") else {}),
            }
            for r in roles
        ]
        components = [
            {"type": 1, "components": buttons[i:i + 5]}
            for i in range(0, len(buttons), 5)
        ]

    r = requests.post(
        f"{DISCORD_API}/channels/{channel_id}/messages",
        headers=_bot_headers(),
        json={"embeds": [embed], "components": components},
        timeout=10,
    )
    return r


def _delete_discord_message(channel_id: str, message_id: str):
    try:
        requests.delete(
            f"{DISCORD_API}/channels/{channel_id}/messages/{message_id}",
            headers=_bot_headers(),
            timeout=8,
        )
    except Exception:
        pass


@app.route("/api/<guild_id>/selfroles", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_selfroles(guild_id):
    path = MODULES_DIR / "SelfRolesConfig.json"
    all_data = _load_json(path)
    guilds = all_data.setdefault("guilds", {})
    guild_cfg = guilds.setdefault(guild_id, {"panels": {}, "auto_roles": [], "reaction_roles": {}})

    if request.method == "GET":
        return jsonify(guild_cfg.get("panels", {}))

    data = request.get_json(force=True)
    title       = data.get("title", "").strip()
    description = data.get("description", "").strip()
    panel_type  = data.get("type", "dropdown")
    channel_id  = data.get("channel_id", "")
    role_ids    = data.get("role_ids", [])

    if not title or not channel_id or not role_ids:
        return jsonify({"error": "title, channel_id and at least one role are required"}), 400

    # Build roles list using live role data
    live_roles = {str(r["id"]): r["name"] for r in _get_guild_roles(guild_id)}
    roles = [{"id": int(rid), "name": live_roles.get(str(rid), str(rid))} for rid in role_ids]

    import time as _time
    panel_id = f"{guild_id}_{int(_time.time())}"
    panel = {
        "type": panel_type,
        "title": title,
        "description": description,
        "roles": roles,
        "channel_id": channel_id,
        "message_id": None,
    }

    # Post to Discord
    resp = _post_panel_to_discord(channel_id, panel_id, panel)
    if resp.ok:
        panel["message_id"] = str(resp.json()["id"])
    else:
        return jsonify({"error": f"Discord API error: {resp.status_code} — {resp.text}"}), 502

    guild_cfg["panels"][panel_id] = panel
    guilds[guild_id] = guild_cfg
    all_data["guilds"] = guilds
    _save_json(path, all_data)
    return jsonify({"ok": True, "panel_id": panel_id, "message_id": panel["message_id"]})


@app.route("/api/<guild_id>/selfroles/<panel_id>", methods=["DELETE"])
@login_required
@_guild_access_required
def api_selfroles_delete(guild_id, panel_id):
    path = MODULES_DIR / "SelfRolesConfig.json"
    all_data = _load_json(path)
    guilds = all_data.get("guilds", {})
    guild_cfg = guilds.get(guild_id, {})
    panels = guild_cfg.get("panels", {})

    panel = panels.pop(panel_id, None)
    if panel and panel.get("message_id") and panel.get("channel_id"):
        _delete_discord_message(panel["channel_id"], panel["message_id"])

    guilds[guild_id] = guild_cfg
    all_data["guilds"] = guilds
    _save_json(path, all_data)
    return jsonify({"ok": True})


# ── API — Dev: App Info & Installation Setup ──────────────────────────────────

@app.route("/api/dev/app-info")
@dev_required
def api_dev_app_info():
    try:
        r = requests.get(
            f"{DISCORD_API}/applications/@me",
            headers=_bot_headers(), timeout=8
        )
        if r.ok:
            return jsonify(r.json())
        return jsonify({"error": f"Discord API {r.status_code}: {r.text}"}), 502
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/dev/setup-installation", methods=["POST"])
@dev_required
def api_dev_setup_installation():
    data = request.get_json(force=True)
    scopes = data.get("scopes", ["bot", "applications.commands"])
    permissions = str(data.get("permissions", "2147601408"))

    # Scopes for user installs don't include "bot"
    user_scopes = [s for s in scopes if s != "bot"]

    payload = {
        "install_params": {"scopes": scopes, "permissions": permissions},
        "integration_types_config": {
            "0": {"oauth2_install_params": {"scopes": scopes, "permissions": permissions}},
            "1": {"oauth2_install_params": {"scopes": user_scopes or ["applications.commands"], "permissions": "0"}},
        },
    }

    try:
        r = requests.patch(
            f"{DISCORD_API}/applications/@me",
            headers={**_bot_headers(), "Content-Type": "application/json"},
            json=payload,
            timeout=10,
        )
        if r.ok:
            app_data = r.json()
            return jsonify({
                "ok": True,
                "install_params": app_data.get("install_params"),
                "integration_types_config": app_data.get("integration_types_config"),
            })
        return jsonify({"error": f"Discord API {r.status_code}: {r.text}"}), 502
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── API — Logging ─────────────────────────────────────────────────────────────

_LOG_CATEGORIES = [
    "message_delete", "message_edit", "member_join", "member_leave",
    "member_update", "role_create", "role_delete", "role_update",
    "channel_create", "channel_delete", "channel_update", "voice_join",
    "voice_leave", "voice_move", "emoji_update", "sticker_update",
    "guild_update", "invite_create", "invite_delete", "ban", "unban",
]
_LOG_DEFAULTS = {
    "enabled": True, "modlog": None, "messagelog": None, "vclog": None,
    "serverlog": None, "joinlog": None, "leavelog": None,
    "modlog_ignore_bots": True, "messagelog_ignore_bots": True,
    "categories": {k: True for k in _LOG_CATEGORIES},
}

@app.route("/api/<guild_id>/logging", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_logging(guild_id):
    path = MODULES_DIR / "LogConfig.json"
    all_data = _load_json(path)
    guilds = all_data.setdefault("guilds", {})

    if request.method == "GET":
        cfg = guilds.get(guild_id, _LOG_DEFAULTS.copy())
        cfg.setdefault("categories", {k: True for k in _LOG_CATEGORIES})
        return jsonify(cfg)

    def _int_or_none(v):
        try: return int(v) if v else None
        except (ValueError, TypeError): return None

    data = request.get_json(force=True)
    current = guilds.get(guild_id, _LOG_DEFAULTS.copy())
    current.setdefault("categories", {k: True for k in _LOG_CATEGORIES})

    for ch_key in ("modlog", "messagelog", "vclog", "serverlog", "joinlog", "leavelog"):
        if ch_key in data:
            current[ch_key] = _int_or_none(data[ch_key])
    for bool_key in ("enabled", "modlog_ignore_bots", "messagelog_ignore_bots"):
        if bool_key in data:
            current[bool_key] = bool(data[bool_key])
    for cat in _LOG_CATEGORIES:
        if cat in data.get("categories", {}):
            current["categories"][cat] = bool(data["categories"][cat])

    guilds[guild_id] = current
    all_data["guilds"] = guilds
    _save_json(path, all_data)
    return jsonify({"ok": True})


# ── API — Prefix ───────────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/prefix", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_prefix(guild_id):
    path = SERVERS_DIR / "prefixes.json"
    all_data = _load_json(path)

    if request.method == "GET":
        return jsonify({"prefix": all_data.get(guild_id, "!")})

    data = request.get_json(force=True)
    prefix = str(data.get("prefix", "!")).strip()[:10] or "!"
    if prefix == "!":
        all_data.pop(guild_id, None)
    else:
        all_data[guild_id] = prefix
    _save_json(path, all_data)
    return jsonify({"ok": True})


# ── API — VC Manager ───────────────────────────────────────────────────────────

@app.route("/api/<guild_id>/vcmanager", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_vcmanager(guild_id):
    path = SERVERS_DIR / "voicemaster_config.json"
    all_data = _load_json(path)

    if request.method == "GET":
        return jsonify(all_data.get(guild_id, {}))

    def _int_or_none(v):
        try: return int(v) if v else None
        except (ValueError, TypeError): return None

    data = request.get_json(force=True)
    current = all_data.get(guild_id, {})

    if "default_name" in data:
        current["default_name"] = str(data["default_name"])[:100]
    if "default_bitrate" in data:
        try: current["default_bitrate"] = max(8, min(384, int(data["default_bitrate"])))
        except (ValueError, TypeError): pass
    if "default_limit" in data:
        try: current["default_limit"] = max(0, min(99, int(data["default_limit"])))
        except (ValueError, TypeError): pass
    if "role" in data:
        current["role"] = _int_or_none(data["role"])

    all_data[guild_id] = current
    _save_json(path, all_data)
    return jsonify({"ok": True})


# ── API — Server Tracker ───────────────────────────────────────────────────────

_TRACKER_STAT_KEYS = ["members", "boosters", "online", "bots", "text", "voice"]

@app.route("/api/<guild_id>/servertracker", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_servertracker(guild_id):
    path = MODULES_DIR / "ServerTrackerConfig.json"
    all_data = _load_json(path)
    guilds = all_data.setdefault("guilds", {})

    _defaults = {k: {"channel_id": None, "format": f"{k.capitalize()}: {{{k if k not in ('text','voice') else k+'_channels'}}}"}
                 for k in _TRACKER_STAT_KEYS}
    _defaults["text"]["format"] = "Text: {text_channels}"
    _defaults["voice"]["format"] = "Voice: {voice_channels}"

    if request.method == "GET":
        return jsonify(guilds.get(guild_id, {"stats": _defaults}))

    data = request.get_json(force=True)
    current = guilds.get(guild_id, {"stats": {k: v.copy() for k, v in _defaults.items()}})
    current.setdefault("stats", {k: v.copy() for k, v in _defaults.items()})

    for stat_key, stat_data in data.get("stats", {}).items():
        if stat_key in _TRACKER_STAT_KEYS:
            current["stats"].setdefault(stat_key, _defaults[stat_key].copy())
            if "format" in stat_data:
                current["stats"][stat_key]["format"] = str(stat_data["format"])[:100]

    guilds[guild_id] = current
    all_data["guilds"] = guilds
    _save_json(path, all_data)
    return jsonify({"ok": True})


# ── API — Social Notifier ──────────────────────────────────────────────────────

@app.route("/api/<guild_id>/socialnotifier", methods=["GET", "POST"])
@login_required
@_guild_access_required
def api_socialnotifier(guild_id):
    path = MODULES_DIR / "SocialNotifierConfig.json"
    all_data = _load_json(path)
    guilds = all_data.setdefault("guilds", {})

    if request.method == "GET":
        return jsonify(guilds.get(guild_id, {}))

    def _int_or_none(v):
        try: return int(v) if v else None
        except (ValueError, TypeError): return None

    data = request.get_json(force=True)
    current = guilds.get(guild_id, {"channels": {}, "accounts": {}, "last_seen": {}})
    current.setdefault("channels", {})
    current.setdefault("accounts", {})
    current.setdefault("last_seen", {})

    if "default_channel" in data:
        ch = _int_or_none(data["default_channel"])
        if ch:
            current["channels"]["default"] = ch
        else:
            current["channels"].pop("default", None)

    if "youtube_accounts" in data:
        accounts = [str(a).strip() for a in data["youtube_accounts"] if str(a).strip()]
        current["accounts"]["youtube.com"] = accounts

    guilds[guild_id] = current
    all_data["guilds"] = guilds
    _save_json(path, all_data)
    return jsonify({"ok": True})


# ── Bot Client ────────────────────────────────────────────────────────────────

@app.route("/client")
@dev_required
def bot_client():
    return render_template("client.html", user=session["user"], bot_token=BOT_TOKEN)

@app.route("/api/client/bot", methods=["PATCH"])
@dev_required
def api_client_bot():
    data = request.get_json(force=True)
    payload = {}
    if "username" in data:
        payload["username"] = data["username"]
    if "avatar" in data:
        payload["avatar"] = data["avatar"]  # base64 data URL or null
    r = requests.patch(f"{DISCORD_API}/users/@me", headers=_bot_headers(), json=payload, timeout=10)
    return (jsonify(r.json()), r.status_code) if r.ok else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/guilds")
@dev_required
def api_client_guilds():
    guild_ids = _get_bot_guild_ids()
    guilds = []
    for gid in guild_ids:
        info = _get_guild_info(str(gid))
        if info:
            guilds.append({
                "id": info.get("id", gid),
                "name": info.get("name", str(gid)),
                "icon": info.get("icon"),
            })
    return jsonify(sorted(guilds, key=lambda g: g["name"].lower()))

@app.route("/api/client/guilds/<guild_id>/channels")
@dev_required
def api_client_channels(guild_id):
    channels = _get_guild_channels(guild_id)
    # Return all channels with type info so client can organise by category
    return jsonify(channels)

@app.route("/api/client/channels/<channel_id>/messages")
@dev_required
def api_client_messages(channel_id):
    params: dict = {"limit": min(int(request.args.get("limit", 50)), 100)}
    if request.args.get("before"):
        params["before"] = request.args["before"]
    if request.args.get("after"):
        params["after"] = request.args["after"]
    r = requests.get(
        f"{DISCORD_API}/channels/{channel_id}/messages",
        headers=_bot_headers(), params=params, timeout=8,
    )
    if r.ok:
        return jsonify(r.json())
    return jsonify({"error": f"Discord {r.status_code}: {r.text}"}), r.status_code

@app.route("/api/client/channels/<channel_id>/messages/<message_id>", methods=["PATCH", "DELETE"])
@dev_required
def api_client_message_manage(channel_id, message_id):
    if request.method == "DELETE":
        r = requests.delete(
            f"{DISCORD_API}/channels/{channel_id}/messages/{message_id}",
            headers=_bot_headers(), timeout=8,
        )
        return ("", 204) if r.status_code in (200, 204) else (jsonify({"error": r.text}), r.status_code)
    data = request.get_json(force=True)
    r = requests.patch(
        f"{DISCORD_API}/channels/{channel_id}/messages/{message_id}",
        headers=_bot_headers(), json={"content": str(data.get("content", ""))[:2000]}, timeout=8,
    )
    return (jsonify(r.json()), r.status_code) if r.ok else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/dms")
@dev_required
def api_client_dms():
    r = requests.get(f"{DISCORD_API}/users/@me/channels", headers=_bot_headers(), timeout=8)
    return jsonify(r.json()) if r.ok else (jsonify([]), 200)

@app.route("/api/client/channels/<channel_id>/pins")
@dev_required
def api_client_pins(channel_id):
    r = requests.get(f"{DISCORD_API}/channels/{channel_id}/pins", headers=_bot_headers(), timeout=8)
    return jsonify(r.json()) if r.ok else (jsonify([]), 200)

@app.route("/api/client/channels/<channel_id>/messages", methods=["POST"])
@dev_required
def api_client_send(channel_id):
    reply_to = request.form.get("reply_to") or (request.get_json(silent=True) or {}).get("reply_to")
    content   = (request.form.get("content") or (request.get_json(silent=True) or {}).get("content", "")).strip()[:2000]

    payload: dict = {}
    if content:
        payload["content"] = content
    if reply_to:
        payload["message_reference"] = {"message_id": reply_to}
    if not payload:
        return jsonify({"error": "Nothing to send"}), 400

    files = request.files.getlist("files")
    if files and files[0].filename:
        form_data = {}
        if payload:
            form_data["payload_json"] = (None, json.dumps(payload), "application/json")
        file_parts = [(f"files[{i}]", (f.filename, f.stream, f.content_type)) for i, f in enumerate(files)]
        r = requests.post(
            f"{DISCORD_API}/channels/{channel_id}/messages",
            headers={"Authorization": f"Bot {BOT_TOKEN}"},
            data={"payload_json": json.dumps(payload)} if payload else {},
            files=[(f"files[{i}]", (f.filename, f.stream, f.content_type)) for i, f in enumerate(files)],
            timeout=30,
        )
    else:
        r = requests.post(
            f"{DISCORD_API}/channels/{channel_id}/messages",
            headers=_bot_headers(), json=payload, timeout=10,
        )

    if r.ok:
        return jsonify(r.json())
    return jsonify({"error": f"Discord {r.status_code}: {r.text}"}), r.status_code

@app.route("/api/client/channels/<channel_id>/stream")
@dev_required
def api_client_stream(channel_id):
    import time as _time

    last_id = request.args.get("after", "")

    def generate():
        nonlocal last_id
        while True:
            try:
                params: dict = {"limit": 20}
                if last_id:
                    params["after"] = last_id
                r = requests.get(
                    f"{DISCORD_API}/channels/{channel_id}/messages",
                    headers=_bot_headers(), params=params, timeout=6,
                )
                if r.ok:
                    msgs = list(reversed(r.json()))  # oldest-first
                    for msg in msgs:
                        if msg["id"] != last_id:
                            last_id = msg["id"]
                            yield f"data: {json.dumps(msg)}\n\n"
            except Exception:
                pass
            _time.sleep(2)

    return app.response_class(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

@app.route("/api/client/channels/<channel_id>/react/<message_id>/<path:emoji>", methods=["PUT", "DELETE"])
@dev_required
def api_client_react(channel_id, message_id, emoji):
    url = f"{DISCORD_API}/channels/{channel_id}/messages/{message_id}/reactions/{emoji}/@me"
    r = (requests.put if request.method == "PUT" else requests.delete)(
        url, headers=_bot_headers(), timeout=8
    )
    return ("", 204) if r.status_code in (200, 204) else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/guilds/<guild_id>/members")
@dev_required
def api_client_members(guild_id):
    params = {"limit": min(int(request.args.get("limit", 100)), 1000)}
    if request.args.get("after"):
        params["after"] = request.args["after"]
    r = requests.get(
        f"{DISCORD_API}/guilds/{guild_id}/members",
        headers=_bot_headers(), params=params, timeout=8,
    )
    return jsonify(r.json()) if r.ok else (jsonify({"error": r.text}), r.status_code)

# ── Bot Client — Server Management ───────────────────────────────────────────

@app.route("/api/client/guilds/<guild_id>", methods=["GET", "PATCH"])
@dev_required
def api_client_guild_manage(guild_id):
    if request.method == "GET":
        r = requests.get(f"{DISCORD_API}/guilds/{guild_id}", headers=_bot_headers(), timeout=8)
        return jsonify(r.json()) if r.ok else (jsonify({"error": r.text}), r.status_code)
    data = request.get_json(force=True)
    allowed = {"name", "verification_level", "default_message_notifications",
               "explicit_content_filter", "afk_channel_id", "afk_timeout",
               "system_channel_id", "description"}
    payload = {k: v for k, v in data.items() if k in allowed}
    r = requests.patch(f"{DISCORD_API}/guilds/{guild_id}", headers=_bot_headers(), json=payload, timeout=10)
    return (jsonify(r.json()), r.status_code) if r.ok else (jsonify({"error": f"Discord {r.status_code}: {r.text}"}), r.status_code)

@app.route("/api/client/guilds/<guild_id>/roles", methods=["GET", "POST"])
@dev_required
def api_client_roles(guild_id):
    if request.method == "GET":
        r = requests.get(f"{DISCORD_API}/guilds/{guild_id}/roles", headers=_bot_headers(), timeout=8)
        return jsonify(r.json()) if r.ok else (jsonify({"error": r.text}), r.status_code)
    data = request.get_json(force=True)
    r = requests.post(f"{DISCORD_API}/guilds/{guild_id}/roles", headers=_bot_headers(), json=data, timeout=10)
    return (jsonify(r.json()), r.status_code) if r.ok else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/guilds/<guild_id>/roles/<role_id>", methods=["PATCH", "DELETE"])
@dev_required
def api_client_role_edit(guild_id, role_id):
    if request.method == "DELETE":
        r = requests.delete(f"{DISCORD_API}/guilds/{guild_id}/roles/{role_id}", headers=_bot_headers(), timeout=10)
        return ("", 204) if r.status_code in (200, 204) else (jsonify({"error": r.text}), r.status_code)
    data = request.get_json(force=True)
    r = requests.patch(f"{DISCORD_API}/guilds/{guild_id}/roles/{role_id}", headers=_bot_headers(), json=data, timeout=10)
    return (jsonify(r.json()), r.status_code) if r.ok else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/channels", methods=["POST"])
@dev_required
def api_client_channel_create():
    data = request.get_json(force=True)
    guild_id = data.pop("guild_id", None)
    if not guild_id:
        return jsonify({"error": "guild_id required"}), 400
    r = requests.post(f"{DISCORD_API}/guilds/{guild_id}/channels", headers=_bot_headers(), json=data, timeout=10)
    return (jsonify(r.json()), r.status_code) if r.ok else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/channels/<channel_id>", methods=["PATCH", "DELETE"])
@dev_required
def api_client_channel_edit(channel_id):
    if request.method == "DELETE":
        r = requests.delete(f"{DISCORD_API}/channels/{channel_id}", headers=_bot_headers(), timeout=10)
        return ("", 204) if r.status_code in (200, 204) else (jsonify({"error": r.text}), r.status_code)
    data = request.get_json(force=True)
    allowed = {"name", "topic", "position", "nsfw", "rate_limit_per_user", "bitrate", "user_limit", "parent_id", "type"}
    payload = {k: v for k, v in data.items() if k in allowed}
    r = requests.patch(f"{DISCORD_API}/channels/{channel_id}", headers=_bot_headers(), json=payload, timeout=10)
    return (jsonify(r.json()), r.status_code) if r.ok else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/guilds/<guild_id>/members/<member_id>", methods=["PATCH", "DELETE"])
@dev_required
def api_client_member_manage(guild_id, member_id):
    if request.method == "DELETE":
        r = requests.delete(f"{DISCORD_API}/guilds/{guild_id}/members/{member_id}", headers=_bot_headers(), timeout=10)
        return ("", 204) if r.status_code in (200, 204) else (jsonify({"error": r.text}), r.status_code)
    data = request.get_json(force=True)
    allowed = {"nick", "roles", "mute", "deaf", "communication_disabled_until"}
    payload = {k: v for k, v in data.items() if k in allowed}
    r = requests.patch(f"{DISCORD_API}/guilds/{guild_id}/members/{member_id}", headers=_bot_headers(), json=payload, timeout=10)
    return (jsonify(r.json()), r.status_code) if r.ok else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/guilds/<guild_id>/bans", methods=["GET"])
@dev_required
def api_client_bans(guild_id):
    r = requests.get(f"{DISCORD_API}/guilds/{guild_id}/bans", headers=_bot_headers(), params={"limit": 100}, timeout=8)
    return jsonify(r.json()) if r.ok else (jsonify({"error": r.text}), r.status_code)

@app.route("/api/client/guilds/<guild_id>/bans/<user_id>", methods=["PUT", "DELETE"])
@dev_required
def api_client_ban_manage(guild_id, user_id):
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        r = requests.put(
            f"{DISCORD_API}/guilds/{guild_id}/bans/{user_id}",
            headers=_bot_headers(),
            json={"delete_message_seconds": data.get("delete_message_seconds", 0)},
            timeout=10,
        )
    else:
        r = requests.delete(f"{DISCORD_API}/guilds/{guild_id}/bans/{user_id}", headers=_bot_headers(), timeout=10)
    return ("", 204) if r.status_code in (200, 204) else (jsonify({"error": r.text}), r.status_code)

# ── API — Random Music (GalixMix) ─────────────────────────────────────────────

@app.route("/api/random-music")
def api_random_music():
    import subprocess
    import random as _random

    cached = _cache_get("galix_music_videos")
    if not cached:
        try:
            result = subprocess.run(
                [
                    "/root/galiximix-venv/bin/yt-dlp",
                    "--flat-playlist", "--print", "id",
                    "--playlist-end", "50",
                    "--no-warnings", "--quiet",
                    "https://www.youtube.com/@GalixitronixMusicOfficial",
                ],
                capture_output=True, text=True, timeout=30,
            )
            ids = [ln.strip() for ln in result.stdout.splitlines() if ln.strip()]
            if ids:
                _cache_set("galix_music_videos", ids, ttl=3600)
                cached = ids
        except Exception:
            pass

    if cached:
        sample = _random.sample(cached, min(10, len(cached)))
        return jsonify({"video_ids": sample})
    return jsonify({"error": "Could not fetch channel videos"}), 503


# ── Error pages ───────────────────────────────────────────────────────────────

@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", message="Page not found."), 404

@app.errorhandler(500)
def server_error(e):
    return render_template("error.html", message="Internal server error."), 500

# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    host = os.getenv("DASHBOARD_HOST", "0.0.0.0")
    port = int(os.getenv("DASHBOARD_PORT", "5000"))
    debug = os.getenv("DASHBOARD_DEBUG", "false").lower() == "true"
    print(f"Starting Galiximix Dashboard on http://{host}:{port}")
    app.run(host=host, port=port, debug=debug, threaded=True)
