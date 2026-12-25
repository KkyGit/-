#!/usr/bin/env python3
"""网络部账号管理后台 —— 零第三方依赖（导出 Excel 时可选 openpyxl）"""
import argparse
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
import urllib.parse
from datetime import datetime, timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
STATIC = BASE / "static"
DB_FILE = DATA / "app.db"
SEED_FILE = DATA / "seed.json"
UPLOAD_DIR = DATA / "uploads"
MAX_UPLOAD_SIZE = 8 * 1024 * 1024
MAX_UPLOAD_COUNT = 20
IMAGE_EXTS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
              ".webp": "image/webp", ".gif": "image/gif"}
DEFAULT_ADMIN = "admin"
DEFAULT_PASSWORD = "admin123"
SINGLE_ORG_NAME = "网络部"
SINGLE_ORG_DESC = "唯一组织，统一管理全部组员"
SESSION_HOURS = 24 * 7
PBKDF2_ITERS = 180000

DEVICE_FIELDS = [
    "device_no", "operator", "slot1_number", "slot1_carrier", "slot1_douyin_uid",
    "slot1_bind_number", "slot1_status", "slot2_number", "slot2_carrier",
    "slot2_douyin_uid", "slot2_bind_number", "slot2_status",
]
SIM_FIELDS = [
    "card_no", "name", "phone", "card_type", "usage_status",
    "douyin_status", "bound_apps", "remark", "carrier",
]
WECHAT_FIELDS = ["operator", "nickname", "wechat_id", "password", "bind_phone", "real_name"]
NOTE_FIELDS = [
    "note_date", "content", "name", "phone", "card_type", "usage_status",
    "douyin_status", "bound_apps", "remark", "carrier",
]
OPTION_CATEGORIES = ["负责人", "运营人", "主副卡", "使用状态", "账号状态", "抖音状态", "运营商", "绑定APP"]
PERM_NAMES = {
    "dashboard": "仪表盘", "devices": "设备账号", "sims": "手机卡", "wechats": "微信号",
    "notes": "备注日志", "cancelled": "注销卡", "options": "选项字典",
    "reports": "客资上报", "review": "客资列表",
    "logs": "操作日志", "settings": "系统设置", "users": "组员管理",
}
PERM_KEYS = list(PERM_NAMES.keys())
DEFAULT_ROLES = {
    "super_admin": ("超级管理员", "全部菜单与操作权限，含账号权限管理", {k: "edit" for k in PERM_KEYS}),
    "operator": ("运营管理员", "可查看并编辑业务数据，不能管理账号权限与系统设置", {
        "dashboard": "view", "devices": "edit", "sims": "edit", "wechats": "edit",
        "notes": "edit", "cancelled": "edit", "options": "edit", "reports": "edit", "review": "none", "logs": "view",
    }),
    "viewer": ("只读查看", "仅可查看业务数据，不能新增、编辑、删除或改状态", {
        "dashboard": "view", "devices": "view", "sims": "view", "wechats": "view",
        "notes": "view", "cancelled": "view", "reports": "view", "review": "none",
    }),
}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_DB_LOCK = threading.RLock()
_DB_CONN = None


def db():
    global _DB_CONN
    if _DB_CONN is None:
        _DB_CONN = sqlite3.connect(DB_FILE, timeout=20, check_same_thread=False, isolation_level=None)
        _DB_CONN.row_factory = sqlite3.Row
        _DB_CONN.execute("PRAGMA journal_mode=WAL")
        _DB_CONN.execute("PRAGMA busy_timeout=10000")
    return _DB_CONN


def hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERS)
    return salt, h.hex()


_VAULT_KEY = hashlib.sha256(b"network-dept-account-admin-password-vault").digest()


def _keystream(nonce, length):
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hmac.new(_VAULT_KEY, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest())
        counter += 1
    return bytes(out[:length])


def encrypt_pw(plain):
    data = plain.encode("utf-8")
    nonce = secrets.token_bytes(16)
    cipher = bytes(a ^ b for a, b in zip(data, _keystream(nonce, len(data))))
    return base64.urlsafe_b64encode(nonce + cipher).decode("ascii")


def decrypt_pw(blob):
    try:
        raw = base64.urlsafe_b64decode(blob.encode("ascii"))
        nonce, cipher = raw[:16], raw[16:]
        return bytes(a ^ b for a, b in zip(cipher, _keystream(nonce, len(cipher)))).decode("utf-8")
    except Exception:
        return ""


def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    with _DB_LOCK:
        conn = db()
        init_schema(conn)


def merge_level(a, b):
    if b == "none":
        return None
    if a == "edit" or b == "edit":
        return "edit"
    return a or b or None


DEFAULT_ORG_TREE = [
    ("设备运营组", "负责设备账号与抖音账号运营",
     {"dashboard": "view", "devices": "edit", "notes": "view"}, 1),
    ("卡务组", "负责手机卡与注销卡管理",
     {"dashboard": "view", "sims": "edit", "cancelled": "edit", "notes": "view"}, 2),
    ("微信运营组", "负责微信账号管理",
     {"dashboard": "view", "wechats": "edit"}, 3),
    ("只读观察组", "仅查看业务数据",
     {"dashboard": "view", "devices": "view", "sims": "view", "wechats": "view",
      "notes": "view", "cancelled": "view"}, 4),
]


def ensure_org_tree(conn):
    """确保组织树存在；兼容从单组织版本恢复回来的数据。"""
    t = now()
    root = conn.execute("SELECT * FROM org_units WHERE parent_id IS NULL ORDER BY id LIMIT 1").fetchone()
    if not root:
        first = conn.execute("SELECT * FROM org_units ORDER BY id LIMIT 1").fetchone()
        if first:
            conn.execute("UPDATE org_units SET parent_id=NULL WHERE id=?", (first["id"],))
            root = conn.execute("SELECT * FROM org_units WHERE id=?", (first["id"],)).fetchone()
    if not root:
        rid = conn.execute(
            "INSERT INTO org_units(parent_id,name,description,sort_order,created_at) VALUES(NULL,?,?,0,?)",
            (SINGLE_ORG_NAME, "顶层组织，统一管理所有下属分组", t)).lastrowid
    else:
        rid = root["id"]
        if "唯一组织" in (root["description"] or ""):
            conn.execute("UPDATE org_units SET description=? WHERE id=?",
                         ("顶层组织，统一管理所有下属分组", rid))
    rebuilt = not conn.execute("SELECT 1 FROM org_units WHERE parent_id=?", (rid,)).fetchone()
    if rebuilt:
        for name, desc, perms, order in DEFAULT_ORG_TREE:
            oid = conn.execute(
                "INSERT INTO org_units(parent_id,name,description,sort_order,created_at) VALUES(?,?,?,?,?)",
                (rid, name, desc, order, t)).lastrowid
            for k, v in perms.items():
                conn.execute("INSERT OR REPLACE INTO org_permissions(org_id,menu_key,level) VALUES(?,?,?)",
                             (oid, k, v))
    conn.execute("UPDATE admins SET org_id=? WHERE org_id IS NULL OR org_id NOT IN (SELECT id FROM org_units)", (rid,))
    if rebuilt:
        by_code = {code: conn.execute(
            "SELECT id FROM org_units WHERE parent_id=? AND name=?", (rid, name)).fetchone()["id"]
            for code, name in (("operator", "设备运营组"), ("viewer", "只读观察组"))}
        for a in conn.execute(
            "SELECT a.id, r.code FROM admins a LEFT JOIN roles r ON r.id=a.role_id WHERE a.org_id=?", (rid,)
        ).fetchall():
            if a["code"] in by_code:
                conn.execute("UPDATE admins SET org_id=? WHERE id=?", (by_code[a["code"]], a["id"]))
    return rid


def init_schema(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        salt TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        last_login TEXT
    );
    CREATE TABLE IF NOT EXISTS roles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        permissions TEXT NOT NULL DEFAULT '{}',
        system INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS org_units (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        parent_id INTEGER,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS org_permissions (
        org_id INTEGER NOT NULL,
        menu_key TEXT NOT NULL,
        level TEXT NOT NULL,
        PRIMARY KEY(org_id, menu_key)
    );
    CREATE TABLE IF NOT EXISTS admin_permissions (
        admin_id INTEGER NOT NULL,
        menu_key TEXT NOT NULL,
        level TEXT NOT NULL,
        PRIMARY KEY(admin_id, menu_key)
    );
    CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        admin_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        FOREIGN KEY(admin_id) REFERENCES admins(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_no TEXT NOT NULL DEFAULT '', operator TEXT NOT NULL DEFAULT '',
        slot1_number TEXT NOT NULL DEFAULT '', slot1_carrier TEXT NOT NULL DEFAULT '',
        slot1_douyin_uid TEXT NOT NULL DEFAULT '', slot1_bind_number TEXT NOT NULL DEFAULT '',
        slot1_status TEXT NOT NULL DEFAULT '', slot2_number TEXT NOT NULL DEFAULT '',
        slot2_carrier TEXT NOT NULL DEFAULT '', slot2_douyin_uid TEXT NOT NULL DEFAULT '',
        slot2_bind_number TEXT NOT NULL DEFAULT '', slot2_status TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sims (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        card_no TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '',
        phone TEXT NOT NULL DEFAULT '', card_type TEXT NOT NULL DEFAULT '',
        usage_status TEXT NOT NULL DEFAULT '', douyin_status TEXT NOT NULL DEFAULT '',
        bound_apps TEXT NOT NULL DEFAULT '', remark TEXT NOT NULL DEFAULT '',
        carrier TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS wechats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        operator TEXT NOT NULL DEFAULT '', nickname TEXT NOT NULL DEFAULT '',
        wechat_id TEXT NOT NULL DEFAULT '', password TEXT NOT NULL DEFAULT '',
        bind_phone TEXT NOT NULL DEFAULT '', real_name TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        note_date TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT '',
        name TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
        card_type TEXT NOT NULL DEFAULT '', usage_status TEXT NOT NULL DEFAULT '',
        douyin_status TEXT NOT NULL DEFAULT '', bound_apps TEXT NOT NULL DEFAULT '',
        remark TEXT NOT NULL DEFAULT '', carrier TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS cancelled (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT NOT NULL DEFAULT '', remark TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        remark TEXT NOT NULL DEFAULT '', files TEXT NOT NULL DEFAULT '[]',
        username TEXT NOT NULL DEFAULT '',
        review_status TEXT NOT NULL DEFAULT 'pending', review_note TEXT NOT NULL DEFAULT '',
        reviewed_by TEXT NOT NULL DEFAULT '', reviewed_at TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS options (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL, value TEXT NOT NULL,
        sort_order INTEGER NOT NULL DEFAULT 0,
        UNIQUE(category, value)
    );
    CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin TEXT NOT NULL, action TEXT NOT NULL, entity TEXT NOT NULL,
        entity_id TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    """)
    admin_cols = [r[1] for r in conn.execute("PRAGMA table_info(admins)").fetchall()]
    if "role_id" not in admin_cols:
        conn.execute("ALTER TABLE admins ADD COLUMN role_id INTEGER")
    if "org_id" not in admin_cols:
        conn.execute("ALTER TABLE admins ADD COLUMN org_id INTEGER")
    if "plain_password" not in admin_cols:
        conn.execute("ALTER TABLE admins ADD COLUMN plain_password TEXT")
    cancelled_cols = [r[1] for r in conn.execute("PRAGMA table_info(cancelled)").fetchall()]
    if "remark" not in cancelled_cols:
        conn.execute("ALTER TABLE cancelled ADD COLUMN remark TEXT NOT NULL DEFAULT ''")
    report_cols = [r[1] for r in conn.execute("PRAGMA table_info(reports)").fetchall()]
    for col, ddl in (("review_status", "TEXT NOT NULL DEFAULT 'pending'"),
                     ("review_note", "TEXT NOT NULL DEFAULT ''"),
                     ("reviewed_by", "TEXT NOT NULL DEFAULT ''"),
                     ("reviewed_at", "TEXT NOT NULL DEFAULT ''")):
        if col not in report_cols:
            conn.execute("ALTER TABLE reports ADD COLUMN %s %s" % (col, ddl))
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    for r in conn.execute("SELECT id, code, permissions FROM roles").fetchall():
        try:
            perms = json.loads(r["permissions"] or "{}")
        except Exception:
            perms = {}
        changed = False
        if "reports" not in perms:
            perms["reports"] = "edit" if r["code"] != "viewer" else "view"
            changed = True
        if "review" not in perms:
            perms["review"] = "edit" if r["code"] == "super_admin" else "none"
            changed = True
        if changed:
            conn.execute("UPDATE roles SET permissions=? WHERE id=?",
                         (json.dumps(perms, ensure_ascii=False), r["id"]))
    for uname, pw in ((DEFAULT_ADMIN, DEFAULT_PASSWORD), ("readonly", "readonly123")):
        conn.execute("UPDATE admins SET plain_password=? WHERE username=? AND plain_password IS NULL",
                     (encrypt_pw(pw), uname))
    for code, (name, desc, perms) in DEFAULT_ROLES.items():
        if not conn.execute("SELECT 1 FROM roles WHERE code=?", (code,)).fetchone():
            conn.execute("INSERT INTO roles(code,name,description,permissions,system,created_at) VALUES(?,?,?,?,1,?)",
                         (code, name, desc, json.dumps(perms, ensure_ascii=False), now()))
    super_id = conn.execute("SELECT id FROM roles WHERE code='super_admin'").fetchone()["id"]
    conn.execute("UPDATE admins SET role_id=? WHERE role_id IS NULL", (super_id,))
    org_id = ensure_org_tree(conn)
    if not conn.execute("SELECT 1 FROM admins LIMIT 1").fetchone():
        salt, h = hash_pw(DEFAULT_PASSWORD)
        conn.execute("INSERT INTO admins(username, salt, password_hash, role_id, org_id, created_at) VALUES(?,?,?,?,?,?)",
                     (DEFAULT_ADMIN, salt, h, super_id, org_id, now()))
    if not conn.execute("SELECT 1 FROM devices LIMIT 1").fetchone() and SEED_FILE.exists():
        load_seed(conn)
    conn.commit()


def load_seed(conn):
    seed = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    t = now()
    for table, rows, fields in [
        ("devices", seed["devices"], DEVICE_FIELDS),
        ("sims", seed["sims"], SIM_FIELDS),
        ("wechats", seed["wechats"], WECHAT_FIELDS),
        ("notes", seed["notes"], NOTE_FIELDS),
    ]:
        for row in rows:
            vals = [str(row.get(f, "") or "") for f in fields]
            conn.execute(
                f"INSERT INTO {table}({','.join(fields)}, created_at, updated_at) VALUES({','.join(['?']*(len(fields)+2))})",
                vals + [t, t],
            )
    for phone in seed.get("cancelled", []):
        conn.execute("INSERT INTO cancelled(phone, created_at) VALUES(?,?)", (str(phone), t))
    for cat, values in seed.get("options", {}).items():
        for i, v in enumerate(values):
            conn.execute("INSERT OR IGNORE INTO options(category, value, sort_order) VALUES(?,?,?)", (cat, str(v), i))
    conn.commit()


def audit(conn, admin, action, entity, entity_id="", detail=""):
    conn.execute("INSERT INTO audit_logs(admin, action, entity, entity_id, detail, created_at) VALUES(?,?,?,?,?,?)",
                 (admin, action, entity, str(entity_id), detail, now()))


class APIError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


class Handler(BaseHTTPRequestHandler):
    server_version = "AccountAdmin/1.0"

    def log_message(self, fmt, *args):
        pass

    # ---------- helpers ----------
    def send_json(self, obj, status=200, extra_headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, filename=None, as_download=False):
        mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
            mime += "; charset=utf-8"
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        if as_download:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(filename))
        self.end_headers()
        self.wfile.write(data)

    def read_json(self, max_bytes=5 * 1024 * 1024):
        length = int(self.headers.get("Content-Length") or 0)
        if length > max_bytes:
            raise APIError(413, "请求体过大")
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            raise APIError(400, "JSON 格式错误")

    def cookie_token(self):
        c = SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except Exception:
            return ""
        return c.get("session").value if "session" in c else ""

    def session_token(self):
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:].strip()
        return self.cookie_token()

    def compute_perms(self, conn, org_id, direct, role_id=None, org_overrides=None):
        perms = {}
        role = conn.execute("SELECT code, permissions FROM roles WHERE id=?", (role_id,)).fetchone() if role_id else None
        if not role:
            role = conn.execute("SELECT code, permissions FROM roles WHERE code='viewer'").fetchone()
        if role and role["code"] == "super_admin":
            return {k: "edit" for k in PERM_KEYS}
        if role:
            try:
                rperms = json.loads(role["permissions"] or "{}")
            except Exception:
                rperms = {}
            for k, v in rperms.items():
                if k in PERM_KEYS and v in ("view", "edit", "none"):
                    perms[k] = None if v == "none" else v
        chain, cur, seen = [], org_id, set()
        while cur and cur not in seen:
            seen.add(cur)
            o = conn.execute("SELECT id, parent_id FROM org_units WHERE id=?", (cur,)).fetchone()
            if not o:
                break
            chain.append(cur)
            cur = o["parent_id"]
        for oid in reversed(chain):
            src = org_overrides.get(oid) if org_overrides and oid in org_overrides else None
            if src is None:
                src = {r["menu_key"]: r["level"] for r in conn.execute(
                    "SELECT menu_key, level FROM org_permissions WHERE org_id=?", (oid,))}
            for k, v in src.items():
                lv = merge_level(perms.get(k), v)
                if lv:
                    perms[k] = lv
                else:
                    perms.pop(k, None)
        for k, v in (direct or {}).items():
            if v == "none":
                perms.pop(k, None)
            elif v in ("view", "edit"):
                perms[k] = v
        return perms

    def resolve_permissions(self, conn, row):
        return self.compute_perms(conn, row["org_id"], self.direct_permissions(conn, row["id"]), row["role_id"])

    def direct_permissions(self, conn, admin_id):
        return {r["menu_key"]: r["level"] for r in conn.execute(
            "SELECT menu_key, level FROM admin_permissions WHERE admin_id=?", (admin_id,))}

    def ensure_self_keeps_users(self, conn, admin, org_overrides=None, direct_override=None, org_id=None, role_id=None):
        if admin["is_super"]:
            return
        direct = direct_override if direct_override is not None else self.direct_permissions(conn, admin["id"])
        perms = self.compute_perms(conn, admin["org_id"] if org_id is None else org_id, direct,
                                   admin["role_id"] if role_id is None else role_id, org_overrides)
        if not perms.get("users"):
            raise APIError(400, "不能移除当前账号自身的「组员管理」权限")

    def admin_info(self, conn, row, include_plain=False):
        role = conn.execute("SELECT code, name FROM roles WHERE id=?",
                            (row["role_id"],)).fetchone() if row["role_id"] else None
        is_super = bool(role and role["code"] == "super_admin")
        org = conn.execute("SELECT name FROM org_units WHERE id=?",
                           (row["org_id"],)).fetchone() if row["org_id"] else None
        perms = {k: "edit" for k in PERM_KEYS} if is_super else self.resolve_permissions(conn, row)
        info = {
            "id": row["id"], "username": row["username"], "role_id": row["role_id"],
            "role_code": role["code"] if role else "",
            "role_name": role["name"] if role else "未分配角色",
            "org_id": row["org_id"], "org_name": org["name"] if org else "未分配组织",
            "permissions": perms,
            "is_super": is_super,
        }
        if include_plain:
            info["plain_password"] = decrypt_pw(row["plain_password"]) if row["plain_password"] else ""
        return info

    def current_admin(self, conn):
        token = self.session_token()
        if not token:
            return None
        row = conn.execute(
            """SELECT a.id, a.username, a.role_id, a.org_id FROM sessions s JOIN admins a ON a.id=s.admin_id
               WHERE s.token=? AND s.expires_at>?""", (token, now())
        ).fetchone()
        return self.admin_info(conn, row) if row else None

    def require_admin(self, conn):
        admin = self.current_admin(conn)
        if not admin:
            raise APIError(401, "登录已过期，请重新登录")
        return admin

    @staticmethod
    def require_perm(admin, key, level="view"):
        p = admin["permissions"].get(key)
        if not p:
            raise APIError(403, "当前账号没有「%s」的访问权限" % PERM_NAMES.get(key, key))
        if level == "edit" and p != "edit":
            raise APIError(403, "当前账号对「%s」只有只读权限" % PERM_NAMES.get(key, key))

    @staticmethod
    def clean(val, max_len=500):
        if val is None:
            return ""
        s = str(val).replace("\x00", "").strip()
        return s[:max_len]

    def fields_from(self, body, names):
        return {f: self.clean(body.get(f, "")) for f in names}

    def query(self):
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}

    # ---------- routing ----------
    def do_GET(self):
        try:
            self.dispatch("GET")
        except APIError as e:
            self.send_json({"ok": False, "error": e.message}, e.code)
        except Exception as e:
            self.log_error("GET %s failed: %r", self.path, e)
            self.send_json({"ok": False, "error": "服务器内部错误: %s" % e}, 500)

    def do_POST(self):
        self.mutate("POST")

    def do_PUT(self):
        self.mutate("PUT")

    def do_PATCH(self):
        self.mutate("PATCH")

    def do_DELETE(self):
        self.mutate("DELETE")

    def mutate(self, method):
        try:
            self.dispatch(method)
        except APIError as e:
            self.send_json({"ok": False, "error": e.message}, e.code)
        except Exception as e:
            self.log_error("%s %s failed: %r", method, self.path, e)
            self.send_json({"ok": False, "error": "服务器内部错误: %s" % e}, 500)

    def dispatch(self, method):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = self.query()
        if path.startswith("/api/"):
            with _DB_LOCK:
                return self.api(db(), method, path, q)
        if method != "GET":
            raise APIError(405, "方法不允许")
        rel = path.lstrip("/") or "index.html"
        target = (STATIC / rel).resolve()
        if not str(target).startswith(str(STATIC.resolve())) or not target.is_file():
            target = STATIC / "index.html"
        return self.send_file(target)

    # ---------- API ----------
    def api(self, conn, method, path, q):
        parts = [p for p in path.split("/") if p]
        root = parts[1] if len(parts) > 1 else ""
        sub = parts[2] if len(parts) > 2 else ""
        sub2 = parts[3] if len(parts) > 3 else ""

        if root == "login" and method == "POST":
            return self.login(conn)
        if root == "me" and method == "GET":
            admin = self.current_admin(conn)
            return self.send_json({"ok": True, "user": admin})
        if root == "logout" and method == "POST":
            token = self.session_token()
            if token:
                conn.execute("DELETE FROM sessions WHERE token=?", (token,))
                conn.commit()
            return self.send_json({"ok": True}, extra_headers={
                "Set-Cookie": "session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"})

        admin = self.require_admin(conn)

        if root == "bootstrap" and method == "GET":
            return self.send_json({"ok": True, "user": admin, "options": self.get_options(conn),
                                   "defaults": {"admin": DEFAULT_ADMIN}, "perm_names": PERM_NAMES})
        if root == "dashboard" and method == "GET":
            self.require_perm(admin, "dashboard")
            return self.send_json({"ok": True, "data": self.dashboard(conn)})
        if root == "options":
            if method == "GET":
                return self.send_json({"ok": True, "options": self.get_options(conn)})
            self.require_perm(admin, "options", "edit")
            return self.options_api(conn, method, sub, sub2)
        if root == "uploads":
            self.require_perm(admin, "reports", "view" if method == "GET" else "edit")
            if method == "POST":
                return self.upload_images(conn, admin)
            if method == "GET" and sub:
                return self.serve_upload(conn, sub, admin)
            raise APIError(405, "方法不允许")
        if root == "reports":
            self.require_perm(admin, "reports", "view" if method == "GET" else "edit")
            return self.reports_api(conn, method, admin, sub)
        if root == "review":
            if not admin["is_super"]:
                raise APIError(403, "仅超级管理员可查看并审核客资列表")
            return self.review_api(conn, method, admin, sub, q)
        if root == "logs" and method == "GET":
            self.require_perm(admin, "logs")
            rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
                                (min(int(q.get("limit", 100)), 500),)).fetchall()
            return self.send_json({"ok": True, "rows": [dict(r) for r in rows]})
        if root == "admins":
            self.require_perm(admin, "users", "view" if method == "GET" else "edit")
            return self.admins_api(conn, method, admin, sub, sub2)
        if root == "org":
            self.require_perm(admin, "users", "view" if method == "GET" else "edit")
            return self.org_api(conn, method, admin, sub, sub2)
        if root == "roles":
            self.require_perm(admin, "users", "view" if method == "GET" else "edit")
            return self.roles_api(conn, method, admin, sub)
        if root == "settings" and sub == "password" and method == "POST":
            return self.change_password(conn, admin)
        if root == "reset" and method == "POST":
            self.require_perm(admin, "settings", "edit")
            body = self.read_json()
            if body.get("confirm") != "RESET":
                raise APIError(400, "请输入 RESET 确认重置")
            conn.execute("DELETE FROM devices")
            conn.execute("DELETE FROM sims")
            conn.execute("DELETE FROM wechats")
            conn.execute("DELETE FROM notes")
            conn.execute("DELETE FROM cancelled")
            conn.execute("DELETE FROM options")
            load_seed(conn)
            audit(conn, admin["username"], "重置数据", "system", "", "恢复为 Excel 初始数据")
            conn.commit()
            return self.send_json({"ok": True})
        if root == "export" and sub == "xlsx" and method == "GET":
            if not any(admin["permissions"].get(k) for k in ("devices", "sims", "wechats", "cancelled")):
                raise APIError(403, "当前账号没有数据导出权限")
            return self.export_xlsx(conn, admin)

        if root in ("devices", "sims", "wechats", "notes", "cancelled"):
            self.require_perm(admin, root, "view" if method == "GET" else "edit")
            return self.entity_api(conn, method, admin, root, sub, sub2, q)

        raise APIError(404, "接口不存在")

    def login(self, conn):
        body = self.read_json()
        username = self.clean(body.get("username", ""), 100)
        password = str(body.get("password", ""))
        row = conn.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
        if not row or not hmac.compare_digest(row["password_hash"], hash_pw(password, row["salt"])[1]):
            raise APIError(401, "账号或密码错误")
        token = secrets.token_urlsafe(32)
        exp = (datetime.now() + timedelta(hours=SESSION_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("INSERT INTO sessions(token, admin_id, created_at, expires_at) VALUES(?,?,?,?)",
                     (token, row["id"], now(), exp))
        conn.execute("UPDATE admins SET last_login=? WHERE id=?", (now(), row["id"]))
        audit(conn, username, "登录", "admin", row["id"], "登录成功")
        conn.commit()
        info = self.admin_info(conn, row)
        return self.send_json({"ok": True, "token": token, "user": info}, extra_headers={
            "Set-Cookie": f"session={token}; Path=/; Max-Age={SESSION_HOURS*3600}; HttpOnly; SameSite=Lax"})

    def get_options(self, conn):
        result = {c: [] for c in OPTION_CATEGORIES}
        for r in conn.execute("SELECT category, value FROM options ORDER BY sort_order, id"):
            result.setdefault(r["category"], []).append(r["value"])
        return result

    def options_api(self, conn, method, sub, sub2):
        if method == "GET":
            return self.send_json({"ok": True, "options": self.get_options(conn)})
        if method == "POST" and not sub:
            body = self.read_json()
            cat = self.clean(body.get("category", ""), 50)
            val = self.clean(body.get("value", ""), 100)
            if not cat or not val:
                raise APIError(400, "分类和选项值不能为空")
            order = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM options WHERE category=?", (cat,)).fetchone()[0]
            conn.execute("INSERT OR IGNORE INTO options(category,value,sort_order) VALUES(?,?,?)", (cat, val, order))
            conn.commit()
            return self.send_json({"ok": True})
        if method == "PUT" and sub:
            body = self.read_json()
            values = body.get("values")
            if not isinstance(values, list):
                raise APIError(400, "values 必须为数组")
            cat = urllib.parse.unquote(sub)
            conn.execute("DELETE FROM options WHERE category=?", (cat,))
            for i, v in enumerate(values):
                v = self.clean(v, 100)
                if v:
                    conn.execute("INSERT OR IGNORE INTO options(category,value,sort_order) VALUES(?,?,?)", (cat, v, i))
            conn.commit()
            return self.send_json({"ok": True, "options": self.get_options(conn)})
        if method == "DELETE" and sub and sub2:
            conn.execute("DELETE FROM options WHERE category=? AND value=?",
                         (urllib.parse.unquote(sub), urllib.parse.unquote(sub2)))
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def ensure_within_own(self, perms, admin):
        if admin["is_super"]:
            return
        for k, v in perms.items():
            if v == "none":
                continue
            own = admin["permissions"].get(k)
            if not own or (v == "edit" and own != "edit"):
                raise APIError(403, "不能授予超过自身的权限：%s" % PERM_NAMES.get(k, k))

    def validate_perms(self, raw, admin):
        if not isinstance(raw, dict):
            raise APIError(400, "权限格式错误")
        out = {}
        for k, v in raw.items():
            if k not in PERM_KEYS or v not in ("view", "edit", "none"):
                continue
            out[k] = v
        self.ensure_within_own(out, admin)
        return out

    def org_api(self, conn, method, admin, sub, sub2):
        if method == "GET" and not sub:
            nodes = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM org_units ORDER BY sort_order, id")}
            for oid, node in nodes.items():
                node["permissions"] = {r["menu_key"]: r["level"] for r in conn.execute(
                    "SELECT menu_key, level FROM org_permissions WHERE org_id=?", (oid,))}
                node["admin_count"] = conn.execute("SELECT COUNT(*) FROM admins WHERE org_id=?", (oid,)).fetchone()[0]
            children = {}
            for oid, node in nodes.items():
                children.setdefault(node["parent_id"], []).append(oid)
            def build(parent):
                return [{**nodes[oid], "children": build(oid)} for oid in children.get(parent, [])]
            return self.send_json({"ok": True, "tree": build(None), "nodes": list(nodes.values()),
                                   "perm_names": PERM_NAMES})
        if method == "GET" and sub == "matrix":
            rows = []
            for a in conn.execute("SELECT id, username, org_id, role_id FROM admins ORDER BY id"):
                info = self.admin_info(conn, a)
                org_chain, cur, seen = [], a["org_id"], set()
                while cur and cur not in seen:
                    seen.add(cur)
                    o = conn.execute("SELECT id, parent_id, name FROM org_units WHERE id=?", (cur,)).fetchone()
                    if not o:
                        break
                    org_chain.append(o["name"])
                    cur = o["parent_id"]
                rows.append({"id": info["id"], "username": info["username"],
                             "org_name": info["org_name"], "org_path": " / ".join(reversed(org_chain)),
                             "role_name": info["role_name"],
                             "is_super": info["is_super"], "permissions": info["permissions"],
                             "direct_permissions": self.direct_permissions(conn, a["id"])})
            return self.send_json({"ok": True, "rows": rows, "perm_names": PERM_NAMES})
        if method == "POST" and not sub:
            body = self.read_json()
            name = self.clean(body.get("name", ""), 60)
            parent_id = int(body.get("parent_id") or 0) or None
            desc = self.clean(body.get("description", ""), 200)
            if not name:
                raise APIError(400, "组织名称不能为空")
            if parent_id and not conn.execute("SELECT 1 FROM org_units WHERE id=?", (parent_id,)).fetchone():
                raise APIError(400, "上级组织不存在")
            order = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM org_units WHERE parent_id IS ?",
                                 (parent_id,)).fetchone()[0]
            cur = conn.execute("INSERT INTO org_units(parent_id,name,description,sort_order,created_at) VALUES(?,?,?,?,?)",
                               (parent_id, name, desc, order, now()))
            audit(conn, admin["username"], "新增组织", "org", cur.lastrowid, name)
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub and sub2 == "permissions":
            oid = int(sub)
            if not conn.execute("SELECT 1 FROM org_units WHERE id=?", (oid,)).fetchone():
                raise APIError(404, "组织不存在")
            body = self.read_json()
            perms = self.validate_perms(body.get("permissions", {}), admin)
            self.ensure_self_keeps_users(conn, admin, org_overrides={oid: perms})
            conn.execute("DELETE FROM org_permissions WHERE org_id=?", (oid,))
            for k, v in perms.items():
                conn.execute("INSERT INTO org_permissions(org_id,menu_key,level) VALUES(?,?,?)", (oid, k, v))
            name = conn.execute("SELECT name FROM org_units WHERE id=?", (oid,)).fetchone()["name"]
            audit(conn, admin["username"], "组织授权", "org", oid,
                  name + "：" + ", ".join(f"{PERM_NAMES[k]}:{v}" for k, v in perms.items()) or "清空本级授权")
            conn.commit()
            return self.send_json({"ok": True})
        if method == "PUT" and sub:
            oid = int(sub)
            row = conn.execute("SELECT * FROM org_units WHERE id=?", (oid,)).fetchone()
            if not row:
                raise APIError(404, "组织不存在")
            body = self.read_json()
            name = self.clean(body.get("name", row["name"]), 60)
            desc = self.clean(body.get("description", row["description"]), 200)
            parent_id = int(body["parent_id"] or 0) or None if "parent_id" in body else row["parent_id"]
            if parent_id == oid:
                raise APIError(400, "上级组织无效")
            if parent_id is not None and not conn.execute("SELECT 1 FROM org_units WHERE id=?", (parent_id,)).fetchone():
                raise APIError(400, "上级组织不存在")
            cur_id, seen = parent_id, set()
            while cur_id and cur_id not in seen:
                if cur_id == oid:
                    raise APIError(400, "不能将组织移动到自身下级")
                seen.add(cur_id)
                p = conn.execute("SELECT parent_id FROM org_units WHERE id=?", (cur_id,)).fetchone()
                cur_id = p["parent_id"] if p else None
            conn.execute("UPDATE org_units SET name=?, description=?, parent_id=? WHERE id=?",
                         (name, desc, parent_id, oid))
            audit(conn, admin["username"], "编辑组织", "org", oid, name)
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            oid = int(sub)
            row = conn.execute("SELECT * FROM org_units WHERE id=?", (oid,)).fetchone()
            if not row:
                raise APIError(404, "组织不存在")
            if conn.execute("SELECT 1 FROM org_units WHERE parent_id=?", (oid,)).fetchone():
                raise APIError(400, "请先删除或移走下级组织")
            if conn.execute("SELECT 1 FROM admins WHERE org_id=?", (oid,)).fetchone():
                raise APIError(400, "该组织下还有组员，请先调整归属")
            conn.execute("DELETE FROM org_permissions WHERE org_id=?", (oid,))
            conn.execute("DELETE FROM org_units WHERE id=?", (oid,))
            audit(conn, admin["username"], "删除组织", "org", oid, row["name"])
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def roles_api(self, conn, method, admin, sub):
        if method == "GET" and not sub:
            rows = conn.execute("SELECT * FROM roles ORDER BY system DESC, id").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["permissions"] = json.loads(d.pop("permissions") or "{}")
                except Exception:
                    d["permissions"] = {}
                d["user_count"] = conn.execute("SELECT COUNT(*) FROM admins WHERE role_id=?", (d["id"],)).fetchone()[0]
                out.append(d)
            return self.send_json({"ok": True, "rows": out, "perm_names": PERM_NAMES})
        if method == "POST" and not sub:
            body = self.read_json()
            name = self.clean(body.get("name", ""), 50)
            desc = self.clean(body.get("description", ""), 200)
            if not name:
                raise APIError(400, "角色名称不能为空")
            perms = self.validate_perms(body.get("permissions", {}), admin)
            code = "role_" + secrets.token_hex(4)
            cur = conn.execute(
                "INSERT INTO roles(code,name,description,permissions,system,created_at) VALUES(?,?,?,?,0,?)",
                (code, name, desc, json.dumps(perms, ensure_ascii=False), now()))
            audit(conn, admin["username"], "新增角色", "role", cur.lastrowid, name)
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub:
            rid = int(sub)
            row = conn.execute("SELECT * FROM roles WHERE id=?", (rid,)).fetchone()
            if not row:
                raise APIError(404, "角色不存在")
            if row["system"]:
                raise APIError(400, "系统内置角色不可修改")
            body = self.read_json()
            name = self.clean(body.get("name", row["name"]), 50)
            desc = self.clean(body.get("description", row["description"]), 200)
            perms = self.validate_perms(body.get("permissions", {}), admin)
            conn.execute("UPDATE roles SET name=?, description=?, permissions=? WHERE id=?",
                         (name, desc, json.dumps(perms, ensure_ascii=False), rid))
            audit(conn, admin["username"], "编辑角色", "role", rid, name)
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            rid = int(sub)
            row = conn.execute("SELECT * FROM roles WHERE id=?", (rid,)).fetchone()
            if not row:
                raise APIError(404, "角色不存在")
            if row["system"]:
                raise APIError(400, "系统内置角色不可删除")
            cnt = conn.execute("SELECT COUNT(*) FROM admins WHERE role_id=?", (rid,)).fetchone()[0]
            if cnt:
                raise APIError(400, "该角色下还有 %d 个管理员，请先调整其角色" % cnt)
            conn.execute("DELETE FROM roles WHERE id=?", (rid,))
            audit(conn, admin["username"], "删除角色", "role", rid, row["name"])
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def admins_api(self, conn, method, admin, sub, sub2=""):
        if method == "GET" and not sub:
            out = []
            for a in conn.execute("SELECT * FROM admins ORDER BY id").fetchall():
                info = self.admin_info(conn, a, include_plain=admin["is_super"])
                info["direct_permissions"] = self.direct_permissions(conn, a["id"])
                info["created_at"] = a["created_at"]
                info["last_login"] = a["last_login"]
                out.append(info)
            return self.send_json({"ok": True, "rows": out})
        if method == "POST" and not sub:
            body = self.read_json()
            username = self.clean(body.get("username", ""), 50)
            password = str(body.get("password", ""))
            if not username or len(username) < 2 or len(password) < 6:
                raise APIError(400, "用户名至少 2 位，密码至少 6 位")
            if conn.execute("SELECT 1 FROM admins WHERE username=?", (username,)).fetchone():
                raise APIError(400, "管理员账号已存在")
            role_id = int(body.get("role_id") or 0)
            role = conn.execute("SELECT * FROM roles WHERE id=?", (role_id,)).fetchone() if role_id else None
            if not role:
                role = conn.execute("SELECT * FROM roles WHERE code='viewer'").fetchone()
            if not role:
                raise APIError(400, "角色不存在")
            if role["code"] == "super_admin" and not admin["is_super"]:
                raise APIError(403, "只有超级管理员可以添加超级管理员")
            org_id = int(body.get("org_id") or 0)
            org = conn.execute("SELECT id, name FROM org_units WHERE id=?", (org_id,)).fetchone() if org_id else None
            if not org:
                org = conn.execute("SELECT id, name FROM org_units ORDER BY id LIMIT 1").fetchone()
            if not org:
                raise APIError(400, "组织不存在")
            direct = self.validate_perms(body.get("direct_permissions", {}), admin)
            self.ensure_within_own(self.compute_perms(conn, org["id"], direct, role["id"]), admin)
            salt, h = hash_pw(password)
            cur = conn.execute(
                "INSERT INTO admins(username,salt,password_hash,role_id,org_id,plain_password,created_at) VALUES(?,?,?,?,?,?,?)",
                (username, salt, h, role["id"], org["id"], encrypt_pw(password), now()))
            for k, v in direct.items():
                conn.execute("INSERT INTO admin_permissions(admin_id,menu_key,level) VALUES(?,?,?)",
                             (cur.lastrowid, k, v))
            audit(conn, admin["username"], "新增组员", "admin", username,
                  "组织：" + org["name"] + "；角色：" + role["name"])
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub and sub2 == "permissions":
            uid = int(sub)
            target = conn.execute("SELECT id, username, org_id, role_id FROM admins WHERE id=?", (uid,)).fetchone()
            if not target:
                raise APIError(404, "管理员不存在")
            body = self.read_json()
            direct = self.validate_perms(body.get("permissions", {}), admin)
            self.ensure_within_own(self.compute_perms(conn, target["org_id"], direct, target["role_id"]), admin)
            if uid == admin["id"]:
                self.ensure_self_keeps_users(conn, admin, direct_override=direct)
            conn.execute("DELETE FROM admin_permissions WHERE admin_id=?", (uid,))
            for k, v in direct.items():
                conn.execute("INSERT INTO admin_permissions(admin_id,menu_key,level) VALUES(?,?,?)", (uid, k, v))
            audit(conn, admin["username"], "账号单独授权", "admin", target["username"],
                  ", ".join(f"{PERM_NAMES[k]}:{v}" for k, v in direct.items()) or "清空单独授权（全部继承组织与角色）")
            conn.commit()
            return self.send_json({"ok": True})
        if method == "PUT" and sub:
            uid = int(sub)
            row = conn.execute("SELECT * FROM admins WHERE id=?", (uid,)).fetchone()
            if not row:
                raise APIError(404, "管理员不存在")
            body = self.read_json()
            changes = []
            new_org_id = row["org_id"]
            new_role_id = row["role_id"]
            if body.get("org_id") is not None:
                oid = int(body["org_id"])
                org = conn.execute("SELECT name FROM org_units WHERE id=?", (oid,)).fetchone()
                if not org:
                    raise APIError(400, "组织不存在")
                new_org_id = oid
                changes.append("组织 → " + org["name"])
            if body.get("role_id") is not None:
                rid = int(body["role_id"])
                role = conn.execute("SELECT * FROM roles WHERE id=?", (rid,)).fetchone()
                if not role:
                    raise APIError(400, "角色不存在")
                old_role = conn.execute("SELECT code FROM roles WHERE id=?", (row["role_id"],)).fetchone()
                if role["code"] == "super_admin" and not admin["is_super"]:
                    raise APIError(403, "只有超级管理员可以设置超级管理员")
                if old_role and old_role["code"] == "super_admin" and role["code"] != "super_admin":
                    cnt = conn.execute(
                        "SELECT COUNT(*) FROM admins a JOIN roles r ON r.id=a.role_id WHERE r.code='super_admin'"
                    ).fetchone()[0]
                    if cnt <= 1:
                        raise APIError(400, "不能降级最后一个超级管理员")
                new_role_id = rid
                changes.append("角色 → " + role["name"])
            if "org_id" in body or "role_id" in body:
                direct = self.direct_permissions(conn, uid)
                self.ensure_within_own(self.compute_perms(conn, new_org_id, direct, new_role_id), admin)
                if uid == admin["id"]:
                    self.ensure_self_keeps_users(conn, admin, org_id=new_org_id, role_id=new_role_id)
                conn.execute("UPDATE admins SET org_id=?, role_id=? WHERE id=?", (new_org_id, new_role_id, uid))
            new_pw = str(body.get("password", ""))
            if new_pw:
                if len(new_pw) < 6:
                    raise APIError(400, "密码至少 6 位")
                salt, h = hash_pw(new_pw)
                conn.execute("UPDATE admins SET salt=?, password_hash=?, plain_password=? WHERE id=?",
                             (salt, h, encrypt_pw(new_pw), uid))
                changes.append("重置密码")
            if changes:
                audit(conn, admin["username"], "编辑组员", "admin", row["username"], "；".join(changes))
                conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            uid = int(sub)
            count = conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
            if count <= 1:
                raise APIError(400, "不能删除最后一个管理员")
            if uid == admin["id"]:
                raise APIError(400, "不能删除当前登录账号")
            row = conn.execute(
                "SELECT a.username, r.code FROM admins a LEFT JOIN roles r ON r.id=a.role_id WHERE a.id=?", (uid,)
            ).fetchone()
            if not row:
                raise APIError(404, "管理员不存在")
            if row["code"] == "super_admin":
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM admins a JOIN roles r ON r.id=a.role_id WHERE r.code='super_admin'"
                ).fetchone()[0]
                if cnt <= 1:
                    raise APIError(400, "不能删除最后一个超级管理员")
            conn.execute("DELETE FROM admin_permissions WHERE admin_id=?", (uid,))
            conn.execute("DELETE FROM sessions WHERE admin_id=?", (uid,))
            conn.execute("DELETE FROM admins WHERE id=?", (uid,))
            audit(conn, admin["username"], "删除管理员", "admin", row["username"], "")
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def change_password(self, conn, admin):
        body = self.read_json()
        old = str(body.get("old_password", ""))
        new = str(body.get("new_password", ""))
        row = conn.execute("SELECT * FROM admins WHERE id=?", (admin["id"],)).fetchone()
        if not hmac.compare_digest(row["password_hash"], hash_pw(old, row["salt"])[1]):
            raise APIError(400, "原密码不正确")
        if len(new) < 6:
            raise APIError(400, "新密码至少 6 位")
        salt, h = hash_pw(new)
        conn.execute("UPDATE admins SET salt=?, password_hash=?, plain_password=? WHERE id=?",
                     (salt, h, encrypt_pw(new), admin["id"]))
        audit(conn, admin["username"], "修改密码", "admin", admin["id"], "")
        conn.commit()
        return self.send_json({"ok": True})

    def dashboard(self, conn):
        d = {}
        d["devices"] = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
        d["dual_slot"] = conn.execute("SELECT COUNT(*) FROM devices WHERE TRIM(slot2_number)<>''").fetchone()[0]
        d["slot1_accounts"] = conn.execute("SELECT COUNT(*) FROM devices WHERE TRIM(slot1_number)<>'' OR TRIM(slot1_douyin_uid)<>''").fetchone()[0]
        d["slot2_accounts"] = conn.execute("SELECT COUNT(*) FROM devices WHERE TRIM(slot2_number)<>'' OR TRIM(slot2_douyin_uid)<>''").fetchone()[0]
        d["sims"] = conn.execute("SELECT COUNT(*) FROM sims").fetchone()[0]
        d["wechats"] = conn.execute("SELECT COUNT(*) FROM wechats").fetchone()[0]
        d["notes"] = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
        d["cancelled"] = conn.execute("SELECT COUNT(*) FROM cancelled").fetchone()[0]
        d["device_status"] = [dict(r) for r in conn.execute(
            """SELECT status, SUM(cnt) AS cnt FROM (
                 SELECT slot1_status AS status, COUNT(*) AS cnt FROM devices WHERE TRIM(slot1_status)<>'' GROUP BY slot1_status
                 UNION ALL SELECT slot2_status, COUNT(*) FROM devices WHERE TRIM(slot2_status)<>'' GROUP BY slot2_status
               ) GROUP BY status ORDER BY cnt DESC""")]
        d["sim_usage"] = [dict(r) for r in conn.execute(
            "SELECT usage_status AS name, COUNT(*) AS cnt FROM sims GROUP BY usage_status ORDER BY cnt DESC")]
        d["sim_douyin"] = [dict(r) for r in conn.execute(
            "SELECT douyin_status AS name, COUNT(*) AS cnt FROM sims GROUP BY douyin_status ORDER BY cnt DESC")]
        d["operator_dist"] = [dict(r) for r in conn.execute(
            """SELECT carrier AS name, SUM(cnt) AS cnt FROM (
                 SELECT slot1_carrier AS carrier, COUNT(*) AS cnt FROM devices WHERE TRIM(slot1_carrier)<>'' GROUP BY slot1_carrier
                 UNION ALL SELECT slot2_carrier, COUNT(*) FROM devices WHERE TRIM(slot2_carrier)<>'' GROUP BY slot2_carrier
               ) GROUP BY carrier ORDER BY cnt DESC""")]
        d["top_operators"] = [dict(r) for r in conn.execute(
            """SELECT operator AS name, COUNT(*) AS cnt FROM devices
               WHERE TRIM(operator)<>'' AND operator NOT IN ('刷机','养号','注销中','禁言','后勤')
               GROUP BY operator ORDER BY cnt DESC LIMIT 10""")]
        d["recent_logs"] = [dict(r) for r in conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT 8")]
        d["recent_notes"] = [dict(r) for r in conn.execute(
            "SELECT id, note_date, content FROM notes ORDER BY note_date DESC, id DESC LIMIT 5")]
        return d

    # ---------- generic entity CRUD ----------
    CONFIG = {
        "devices": ("devices", "device_no", DEVICE_FIELDS,
                    ["device_no", "operator", "slot1_number", "slot1_carrier", "slot1_douyin_uid",
                     "slot1_bind_number", "slot1_status", "slot2_number", "slot2_carrier",
                     "slot2_douyin_uid", "slot2_bind_number", "slot2_status"], "设备账号"),
        "sims": ("sims", "card_no", SIM_FIELDS,
                 ["card_no", "name", "phone", "card_type", "usage_status",
                  "douyin_status", "bound_apps", "remark", "carrier"], "手机卡"),
        "wechats": ("wechats", "wechat_id", WECHAT_FIELDS,
                    ["operator", "nickname", "wechat_id", "password", "bind_phone", "real_name"], "微信号"),
        "notes": ("notes", "note_date", NOTE_FIELDS,
                  ["note_date", "content", "name", "phone", "card_type", "usage_status",
                   "douyin_status", "bound_apps", "remark", "carrier"], "备注日志"),
    }

    def entity_api(self, conn, method, admin, root, sub, sub2, q):
        if root == "cancelled":
            return self.cancelled_api(conn, method, admin, sub, q)
        table, order_col, fields, search_cols, label = self.CONFIG[root]

        if method == "GET" and not sub:
            where, params = [], []
            kw = self.clean(q.get("q", ""), 100)
            if kw:
                where.append("(" + " OR ".join(f"{c} LIKE ?" for c in search_cols) + ")")
                params.extend(["%" + kw + "%"] * len(search_cols))
            for param, cols in [
                ("operator", ["operator"]), ("status", ["slot1_status", "slot2_status"]),
                ("carrier", ["slot1_carrier", "slot2_carrier"]),
                ("name", ["name", "real_name"]), ("usage", ["usage_status"]),
                ("douyin", ["douyin_status"]), ("card_type", ["card_type"]),
                ("date", ["note_date"]),
            ]:
                val = self.clean(q.get(param, ""), 100)
                matched = [c for c in cols if c in fields]
                if val and val != "全部" and matched:
                    where.append("(" + " OR ".join(f"{c}=?" for c in matched) + ")")
                    params.extend([val] * len(matched))
            slot = self.clean(q.get("slot", ""), 10)
            if root == "devices" and slot == "dual":
                where.append("TRIM(slot2_number)<>''")
            elif root == "devices" and slot == "single":
                where.append("TRIM(slot1_number)<>'' AND TRIM(slot2_number)=''")
            elif root == "devices" and slot == "empty":
                where.append("TRIM(slot1_number)='' AND TRIM(slot2_number)=''")
            clause = (" WHERE " + " AND ".join(where)) if where else ""
            total = conn.execute(f"SELECT COUNT(*) FROM {table}{clause}", params).fetchone()[0]
            size = max(1, min(int(q.get("size", 20)), 200))
            page = max(1, int(q.get("page", 1)))
            sort = q.get("sort", "id")
            direction = "ASC" if q.get("dir", "desc").lower() == "asc" else "DESC"
            if sort not in fields + ["id", "created_at", "updated_at"]:
                sort = "id"
            rows = conn.execute(
                f"SELECT * FROM {table}{clause} ORDER BY {sort} {direction}, id DESC LIMIT ? OFFSET ?",
                params + [size, (page - 1) * size],
            ).fetchall()
            return self.send_json({"ok": True, "rows": [dict(r) for r in rows],
                                   "total": total, "page": page, "size": size})

        if method == "POST" and not sub:
            body = self.read_json()
            vals = self.fields_from(body, fields)
            t = now()
            cols = ",".join(fields) + ",created_at,updated_at"
            cur = conn.execute(f"INSERT INTO {table}({cols}) VALUES({','.join(['?']*(len(fields)+2))})",
                               [vals[f] for f in fields] + [t, t])
            audit(conn, admin["username"], "新增", label, cur.lastrowid,
                  " / ".join(f"{f}={vals[f]}" for f in fields[:3] if vals[f]))
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid, "row": dict(
                conn.execute(f"SELECT * FROM {table} WHERE id=?", (cur.lastrowid,)).fetchone())})

        if method == "PATCH" and sub and sub2 == "status":
            return self.quick_status(conn, admin, root, table, label, int(sub))

        if method == "POST" and sub == "batch-status":
            return self.batch_status(conn, admin, root, table, label)

        if method == "PUT" and sub:
            rid = int(sub)
            old = conn.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()
            if not old:
                raise APIError(404, "记录不存在")
            body = self.read_json()
            vals = self.fields_from(body, fields)
            conn.execute(
                f"UPDATE {table} SET {','.join(f+'=?' for f in fields)}, updated_at=? WHERE id=?",
                [vals[f] for f in fields] + [now(), rid],
            )
            changes = [f"{f}: {old[f] or '空'} → {vals[f] or '空'}" for f in fields if old[f] != vals[f]]
            audit(conn, admin["username"], "编辑", label, rid, "；".join(changes)[:500])
            conn.commit()
            return self.send_json({"ok": True, "row": dict(
                conn.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone())})

        if method == "DELETE" and sub:
            rid = int(sub)
            row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            conn.execute(f"DELETE FROM {table} WHERE id=?", (rid,))
            audit(conn, admin["username"], "删除", label, rid, f"{order_col}={row[order_col]}")
            conn.commit()
            return self.send_json({"ok": True})

        raise APIError(405, "方法不允许")

    def quick_status(self, conn, admin, root, table, label, rid):
        body = self.read_json()
        row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()
        if not row:
            raise APIError(404, "记录不存在")
        if root == "devices":
            slot = str(body.get("slot", "1"))
            if slot not in ("1", "2"):
                raise APIError(400, "卡槽参数错误")
            field = f"slot{slot}_status"
        else:
            field = str(body.get("field", ""))
            if field not in ("usage_status", "douyin_status"):
                raise APIError(400, "状态字段错误")
        value = self.clean(body.get("status", ""), 100)
        old = row[field]
        conn.execute(f"UPDATE {table} SET {field}=?, updated_at=? WHERE id=?", (value, now(), rid))
        desc = f"{field}: {old or '空'} → {value or '空'}"
        audit(conn, admin["username"], "修改状态", label, rid, desc)
        conn.commit()
        return self.send_json({"ok": True, "row": dict(
            conn.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone())})

    def batch_status(self, conn, admin, root, table, label):
        body = self.read_json()
        ids = body.get("ids") or []
        if not isinstance(ids, list) or not ids:
            raise APIError(400, "请先选择记录")
        ids = [int(i) for i in ids if str(i).isdigit()][:500]
        value = self.clean(body.get("status", ""), 100)
        if root == "devices":
            slot = str(body.get("slot", "1"))
            if slot not in ("1", "2"):
                raise APIError(400, "卡槽参数错误")
            field = f"slot{slot}_status"
        else:
            field = str(body.get("field", ""))
            if field not in ("usage_status", "douyin_status"):
                raise APIError(400, "状态字段错误")
        marks = ",".join("?" * len(ids))
        conn.execute(f"UPDATE {table} SET {field}=?, updated_at=? WHERE id IN ({marks})",
                     [value, now()] + ids)
        audit(conn, admin["username"], "批量修改状态", label, f"{len(ids)}条", f"{field} → {value or '空'}")
        conn.commit()
        return self.send_json({"ok": True, "count": len(ids)})

    def cancelled_api(self, conn, method, admin, sub, q):
        if method == "GET":
            kw = self.clean(q.get("q", ""), 100)
            if kw:
                rows = conn.execute("SELECT * FROM cancelled WHERE phone LIKE ? OR remark LIKE ? ORDER BY id DESC",
                                    ("%" + kw + "%", "%" + kw + "%")).fetchall()
            else:
                rows = conn.execute("SELECT * FROM cancelled ORDER BY id DESC").fetchall()
            return self.send_json({"ok": True, "rows": [dict(r) for r in rows], "total": len(rows)})
        if method == "POST":
            body = self.read_json()
            phone = self.clean(body.get("phone", ""), 50)
            remark = self.clean(body.get("remark", ""), 500)
            if not phone:
                raise APIError(400, "号码不能为空")
            cur = conn.execute("INSERT INTO cancelled(phone, remark, created_at) VALUES(?,?,?)", (phone, remark, now()))
            audit(conn, admin["username"], "新增注销卡", "注销卡", cur.lastrowid,
                  phone + (" · " + remark if remark else ""))
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub:
            row = conn.execute("SELECT * FROM cancelled WHERE id=?", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            body = self.read_json()
            phone = self.clean(body.get("phone", ""), 50)
            remark = self.clean(body.get("remark", ""), 500)
            if not phone:
                raise APIError(400, "号码不能为空")
            conn.execute("UPDATE cancelled SET phone=?, remark=? WHERE id=?", (phone, remark, int(sub)))
            audit(conn, admin["username"], "编辑注销卡", "注销卡", sub,
                  f"{row['phone']} → {phone}" + (f" · {remark}" if remark else ""))
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            row = conn.execute("SELECT * FROM cancelled WHERE id=?", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            conn.execute("DELETE FROM cancelled WHERE id=?", (int(sub),))
            audit(conn, admin["username"], "删除注销卡", "注销卡", sub, row["phone"])
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    # ---------- 客资上报：多图上传与凭证记录 ----------
    @staticmethod
    def _safe_upload_name(name):
        name = str(name or "").strip()
        if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
            raise APIError(400, "文件名不合法")
        return name

    @staticmethod
    def _image_ext(blob):
        if blob.startswith(b"\x89PNG\r\n\x1a\n"):
            return ".png"
        if blob.startswith(b"\xff\xd8\xff"):
            return ".jpg"
        if blob.startswith((b"GIF87a", b"GIF89a")):
            return ".gif"
        if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
            return ".webp"
        return ""

    def upload_images(self, conn, admin):
        body = self.read_json(25 * 1024 * 1024)
        images = body.get("images")
        if not isinstance(images, list) or not images:
            raise APIError(400, "请选择要上传的图片")
        if len(images) > MAX_UPLOAD_COUNT:
            raise APIError(400, "单次最多上传 %d 张图片" % MAX_UPLOAD_COUNT)
        saved = []
        for item in images:
            if not isinstance(item, dict):
                raise APIError(400, "图片数据格式错误")
            raw = str(item.get("data") or "")
            if raw.startswith("data:"):
                raw = raw.split(",", 1)[1] if "," in raw else ""
            try:
                blob = base64.b64decode(raw, validate=True)
            except Exception:
                raise APIError(400, "图片编码格式错误")
            if not blob:
                raise APIError(400, "图片内容为空")
            if len(blob) > MAX_UPLOAD_SIZE:
                raise APIError(400, "单张图片不能超过 8MB")
            ext = self._image_ext(blob)
            if not ext:
                raise APIError(400, "仅支持 JPG / PNG / WEBP / GIF 图片")
            fname = datetime.now().strftime("%Y%m%d%H%M%S") + "_" + secrets.token_hex(6) + ext
            (UPLOAD_DIR / fname).write_bytes(blob)
            saved.append({"name": fname, "url": "/api/uploads/" + fname, "size": len(blob)})
        audit(conn, admin["username"], "上传凭证", "客资上报", f"{len(saved)}张", "上传单据截图")
        conn.commit()
        return self.send_json({"ok": True, "files": saved})

    def serve_upload(self, conn, name, admin):
        safe = self._safe_upload_name(name)
        ext = Path(safe).suffix.lower()
        if ext not in IMAGE_EXTS:
            raise APIError(400, "不支持的文件类型")
        owned = False
        sql = "SELECT files FROM reports" if admin["is_super"] else "SELECT files FROM reports WHERE username=?"
        params = () if admin["is_super"] else (admin["username"],)
        for r in conn.execute(sql, params).fetchall():
            try:
                if safe in json.loads(r["files"] or "[]"):
                    owned = True
                    break
            except Exception:
                pass
        if not owned:
            raise APIError(404, "图片不存在")
        target = (UPLOAD_DIR / safe).resolve()
        if not str(target).startswith(str(UPLOAD_DIR.resolve())) or not target.is_file():
            raise APIError(404, "图片不存在")
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", IMAGE_EXTS[ext])
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _validate_files(self, files):
        if not isinstance(files, list) or len(files) > MAX_UPLOAD_COUNT:
            raise APIError(400, "图片数量不合法")
        out = []
        for f in files:
            name = self._safe_upload_name(f)
            if Path(name).suffix.lower() not in IMAGE_EXTS or not (UPLOAD_DIR / name).is_file():
                raise APIError(400, "图片不存在或类型不支持")
            if name not in out:
                out.append(name)
        return out

    def reports_api(self, conn, method, admin, sub):
        if method == "GET":
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM reports WHERE username=? ORDER BY id DESC", (admin["username"],)).fetchall()]
            for r in rows:
                try:
                    r["files"] = json.loads(r["files"] or "[]")
                except Exception:
                    r["files"] = []
            return self.send_json({"ok": True, "rows": rows, "total": len(rows)})
        if method == "POST":
            body = self.read_json()
            remark = self.clean(body.get("remark", ""), 500)
            files = self._validate_files(body.get("files", []))
            if not files:
                raise APIError(400, "请至少上传一张图片")
            t = now()
            cur = conn.execute(
                "INSERT INTO reports(remark, files, username, created_at, updated_at) VALUES(?,?,?,?,?)",
                (remark, json.dumps(files, ensure_ascii=False), admin["username"], t, t))
            audit(conn, admin["username"], "新增", "客资上报", cur.lastrowid,
                  f"{len(files)}张图片" + (" · " + remark if remark else ""))
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub:
            row = conn.execute("SELECT * FROM reports WHERE id=?", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            if row["username"] != admin["username"]:
                raise APIError(403, "只能修改自己上报的记录")
            body = self.read_json()
            remark = self.clean(body.get("remark", ""), 500)
            try:
                current = json.loads(row["files"] or "[]")
            except Exception:
                current = []
            files = self._validate_files(body.get("files", current))
            conn.execute("UPDATE reports SET remark=?, files=?, updated_at=? WHERE id=?",
                         (remark, json.dumps(files, ensure_ascii=False), now(), int(sub)))
            audit(conn, admin["username"], "编辑", "客资上报", sub, remark or "更新凭证")
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            row = conn.execute("SELECT * FROM reports WHERE id=?", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            if row["username"] != admin["username"]:
                raise APIError(403, "只能删除自己上报的记录")
            try:
                files = json.loads(row["files"] or "[]")
            except Exception:
                files = []
            conn.execute("DELETE FROM reports WHERE id=?", (int(sub),))
            audit(conn, admin["username"], "删除", "客资上报", sub, row["remark"] or f"{len(files)}张图片")
            conn.commit()
            for f in files:
                try:
                    (UPLOAD_DIR / self._safe_upload_name(f)).unlink(missing_ok=True)
                except Exception:
                    pass
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def review_api(self, conn, method, admin, sub, q):
        if method == "GET" and not sub:
            status = self.clean(q.get("status", ""), 20)
            if status in ("pending", "approved", "rejected"):
                rows = conn.execute(
                    "SELECT * FROM reports WHERE review_status=? ORDER BY id DESC", (status,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM reports ORDER BY id DESC").fetchall()
            out = []
            for row in rows:
                r = dict(row)
                try:
                    r["files"] = json.loads(r["files"] or "[]")
                except Exception:
                    r["files"] = []
                out.append(r)
            return self.send_json({"ok": True, "rows": out, "total": len(out)})
        if method == "POST" and sub:
            row = conn.execute("SELECT * FROM reports WHERE id=?", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            body = self.read_json()
            status = self.clean(body.get("status", ""), 20)
            if status not in ("approved", "rejected"):
                raise APIError(400, "审核结果只能是通过或驳回")
            note = self.clean(body.get("note", ""), 500)
            label = "通过" if status == "approved" else "驳回"
            conn.execute(
                "UPDATE reports SET review_status=?, review_note=?, reviewed_by=?, reviewed_at=? WHERE id=?",
                (status, note, admin["username"], now(), int(sub)))
            audit(conn, admin["username"], "审核客资", "客资列表", sub,
                  f"{label}" + (" · " + note if note else ""))
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    # ---------- Excel export ----------
    def export_xlsx(self, conn, admin):
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        except ImportError:
            raise APIError(500, "服务器未安装 openpyxl，无法导出 Excel")
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        head_fill = PatternFill("solid", fgColor="1E3A5F")
        head_font = Font(name="Arial", bold=True, color="FFFFFF", size=10)
        title_font = Font(name="Arial", bold=True, color="1E3A5F", size=14)
        thin = Border(*[Side(style="thin", color="D9E1EC")] * 4)

        def make_sheet(name, title, headers, rows, start_col=4, count_cell=None):
            ws = wb.create_sheet(name)
            ws.cell(2, start_col, title).font = title_font
            if count_cell:
                col = openpyxl.utils.get_column_letter(start_col)
                ws.cell(3, start_col - 2, "总数")
                ws.cell(3, start_col - 1, f"=COUNTA({col}4:{col}{max(4, 3+len(rows))})")
            for i, h in enumerate(headers):
                c = ws.cell(3, start_col + i, h)
                c.font, c.fill = head_font, head_fill
                c.alignment = Alignment(horizontal="center", vertical="center")
                c.border = thin
                ws.column_dimensions[openpyxl.utils.get_column_letter(start_col + i)].width = max(13, len(str(h)) * 2 + 3)
            for r, row in enumerate(rows, 4):
                for i, val in enumerate(row):
                    c = ws.cell(r, start_col + i, val)
                    c.font = Font(name="Arial", size=10)
                    c.border = thin
            ws.freeze_panes = ws.cell(4, start_col)
            return ws

        devs = conn.execute("SELECT * FROM devices ORDER BY id").fetchall()
        make_sheet("账号清单 ", "网络部设备信息登记 Network Department Equipment Information Registration",
                   ["设备编号", "运营人", "卡槽1", "运营商", "抖音uid", "绑定号码", "账号状态",
                    "卡槽2", "运营商", "抖音uid", "绑定号码", "账号状态"],
                   [[d[f] for f in DEVICE_FIELDS] for d in devs], 4, True)
        sims = conn.execute("SELECT * FROM sims ORDER BY id").fetchall()
        make_sheet("手机卡", "手机卡信息登记 Mobile SIM card information registration",
                   ["编号", "姓名", "手机号码", "主副卡", "使用情况", "抖音状态", "绑定APP", "备注", "运营商"],
                   [[s[f] for f in SIM_FIELDS] for s in sims], 6, True)
        wxs = conn.execute("SELECT * FROM wechats ORDER BY id").fetchall()
        make_sheet("微信号", "网络部微信登记 Network Department WeChat Sign-up",
                   ["运营人", "微信名称", "微信号", "密码", "绑定号码", "实名"],
                   [[w[f] for f in WECHAT_FIELDS] for w in wxs], 6, True)
        notes = conn.execute("SELECT * FROM notes ORDER BY id").fetchall()
        ws = wb.create_sheet("备注")
        for r, n in enumerate(notes, 2):
            ws.cell(r, 2, n["note_date"])
            ws.cell(r, 3, n["content"])
        ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 14, 70
        ws = wb.create_sheet("注销卡")
        ws.cell(1, 3, "注销号码")
        ws.cell(1, 4, "备注")
        for r, c in enumerate(conn.execute("SELECT phone, remark FROM cancelled ORDER BY id").fetchall(), 2):
            ws.cell(r, 3, c["phone"])
            ws.cell(r, 4, c["remark"])
        ws = wb.create_sheet("客资上报")
        ws.cell(1, 3, "上报人")
        ws.cell(1, 4, "备注")
        ws.cell(1, 5, "凭证图片")
        ws.cell(1, 6, "上报时间")
        ws.cell(1, 7, "审核状态")
        ws.cell(1, 8, "审核意见")
        ws.cell(1, 9, "审核人")
        status_label = {"pending": "待审核", "approved": "已通过", "rejected": "已驳回"}
        sql = "SELECT * FROM reports ORDER BY id" if admin["is_super"] else \
              "SELECT * FROM reports WHERE username=? ORDER BY id"
        params = () if admin["is_super"] else (admin["username"],)
        for r, p in enumerate(conn.execute(sql, params).fetchall(), 2):
            ws.cell(r, 3, p["username"])
            ws.cell(r, 4, p["remark"])
            ws.cell(r, 5, "、".join(json.loads(p["files"] or "[]")))
            ws.cell(r, 6, p["created_at"])
            ws.cell(r, 7, status_label.get(p["review_status"], p["review_status"]))
            ws.cell(r, 8, p["review_note"])
            ws.cell(r, 9, p["reviewed_by"])
        ws = wb.create_sheet("下拉菜单")
        for i, cat in enumerate(OPTION_CATEGORIES, 2):
            ws.cell(2, i, cat).font = head_font
            ws.cell(2, i).fill = head_fill
            for r, v in enumerate(self.get_options(conn).get(cat, []), 3):
                ws.cell(r, i, v)

        import io
        buf = io.BytesIO()
        wb.save(buf)
        audit(conn, admin["username"], "导出", "Excel", "", "导出全量数据")
        conn.commit()
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" +
                         urllib.parse.quote("网络部设备信息登记_" + datetime.now().strftime("%Y%m%d") + ".xlsx"))
        self.send_header("Content-Length", str(len(buf.getvalue())))
        self.end_headers()
        self.wfile.write(buf.getvalue())


def main():
    ap = argparse.ArgumentParser(description="网络部账号管理后台")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    init_db()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"账号管理后台已启动: http://{args.host}:{args.port}  默认账号 {DEFAULT_ADMIN} / {DEFAULT_PASSWORD}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
