#!/usr/bin/env python3
"""网络部账号管理后台 —— MySQL 存储（依赖 pymysql，导出 Excel 时可选 openpyxl）"""
import argparse
import base64
import decimal
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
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
MYSQL_CONFIG_FILE = DATA / "mysql.json"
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
    "devices": "设备账号", "sims": "手机卡", "wechats": "微信号",
    "notes": "备注日志", "cancelled": "注销卡", "options": "选项字典",
    "reports": "客资上报", "review": "客资列表", "leads": "客资信息", "lookup": "客资查询",
    "employees": "人员管理", "departments": "部门管理", "logs": "操作日志", "users": "账号管理",
    "screen_signs": "网络签单", "screen_visits": "到访记录",
}
# 支持软删除的业务台账：表名 -> (显示名称, 回收站摘要字段)
TRASH_TABLES = {
    "devices": ("设备账号", "device_no"),
    "sims": ("手机卡", "card_no"),
    "wechats": ("微信号", "wechat_id"),
    "notes": ("备注日志", "note_date"),
    "cancelled": ("注销卡", "phone"),
    "reports": ("客资上报", "remark"),
    "leads": ("客资信息", "contact"),
}
PERM_KEYS = list(PERM_NAMES.keys())
DEFAULT_ROLES = {
    "super_admin": ("超级管理员", "全部菜单与操作权限，含账号权限管理", {k: "edit" for k in PERM_KEYS}),
    "operator": ("运营管理员", "可查看并编辑业务数据，不能管理账号权限", {
        "devices": "edit", "sims": "edit", "wechats": "edit",
        "notes": "edit", "cancelled": "edit", "options": "edit", "reports": "edit", "review": "none", "leads": "none", "lookup": "edit", "employees": "view", "departments": "view", "logs": "view",
    }),
    "viewer": ("只读查看", "仅可查看业务数据，不能新增、编辑、删除或改状态", {
        "devices": "view", "sims": "view", "wechats": "view",
        "notes": "view", "cancelled": "view", "reports": "view", "review": "none", "leads": "none", "lookup": "none", "employees": "none", "departments": "none",
    }),
}

DEFAULT_SIGN_ORDERS = [
    ("戴总", "58.8w", "", "黄振栋"), ("罗总", "66w", "", "韦立杰"), ("欧建华", "70w", "", "谭韦业"),
    ("马洪波", "73.8w", "", "华坚达"), ("阮腾清", "70w", "", "潘才宇"), ("王学奎", "78w", "", "韦立杰"),
    ("章总", "70w", "", "韦立杰"), ("严总", "66.8w", "", "黄振栋"), ("黄小姐", "68w", "", "廖李"),
    ("郭总", "68w", "", "韦立杰"), ("李总", "73w", "", "钟成安"), ("林总(拼)", "120w", "", "李芳玲"),
    ("周总", "65.8w", "", "欧潇"),
]
TODAY_STR = datetime.now().strftime("%Y-%m-%d")
DEFAULT_VISITS = [
    ("戴总", TODAY_STR, "", "黄振栋"), ("罗总", TODAY_STR, "", "韦立杰"), ("欧建华", TODAY_STR, "", "谭韦业"),
    ("马洪波", TODAY_STR, "", "华坚达"), ("阮腾清", TODAY_STR, "", "潘才宇"), ("王学奎", TODAY_STR, "", "韦立杰"),
    ("章总", TODAY_STR, "", "韦立杰"), ("严总", TODAY_STR, "", "黄振栋"), ("黄小姐", TODAY_STR, "", "廖李"),
    ("郭总", TODAY_STR, "", "韦立杰"),
]
SCREEN_LIST_CONFIG = {
    "screen-signs": {
        "table": "screen_sign_orders", "perm": "screen_signs", "label": "网络签单",
        "title_key": "screen_sign_title", "default_title": "2026年网络签单",
        "fields": (("customer", "客户", 191), ("amount", "签单金额", 64),
                   ("source", "来源", 191), ("owner", "签单人", 191)),
    },
    "screen-visits": {
        "table": "screen_visits", "perm": "screen_visits", "label": "到访记录",
        "title_key": "screen_visit_title", "default_title": "今日到访记录",
        "fields": (("customer", "客户", 191), ("visit_time", "到访时间", 64),
                   ("source", "来源", 191), ("receiver", "接待人", 191)),
    },
}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


LEAD_FIELD_ALIASES = {
    "lead_date": ("日期", "时间", "录入日期", "lead_date"),
    "contact": ("联系方式", "微信号", "微信", "手机号", "手机", "电话", "账号", "contact"),
    "uid": ("抖音uid", "抖音号", "抖音id", "uid"),
    "source": ("来源", "平台", "source"),
    "interceptor": ("拦截人", "接待人", "interceptor"),
    "gender": ("性别", "gender"),
    "ip_region": ("ip属地", "属地", "地区", "ip_region"),
    "situation": ("情况", "意向", "需求", "描述", "situation"),
    "dock_person": ("对接人", "承接人", "dock_person"),
    "status": ("状态", "status"),
    "remark": ("备注", "remark"),
}
LEAD_FIELD_LIMITS = {
    "lead_date": 64, "contact": 191, "uid": 191, "source": 255,
    "interceptor": 255, "gender": 64, "ip_region": 255,
    "situation": 2000, "dock_person": 255, "status": 255, "remark": 2000,
}
REPORT_LEAD_LIMITS = {
    "contact": 191, "uid": 191, "source": 255,
    "gender": 64, "ip_region": 255, "situation": 2000,
}


def extract_lead_fields(text):
    """从上报备注文本中按「标签：值」提取客资字段，不依赖外部 LLM；返回字段与未识别片段。"""
    out = {k: "" for k in LEAD_FIELD_ALIASES}
    out["lead_date"] = datetime.now().strftime("%Y-%m-%d")
    unparsed = []
    pattern = r"(?<!\S)([^\s:：=]{1,12})\s*[:：=]\s*(.+?)(?=\s+[^\s:：=]{1,12}\s*[:：=]|$)"
    for line in re.split(r"[\n\r;；]+", text or ""):
        line = line.strip()
        if not line:
            continue
        matches = list(re.finditer(pattern, line))
        if not matches:
            unparsed.append(line)
            continue
        pos = 0
        for m in matches:
            gap = line[pos:m.start()].strip()
            if gap:
                unparsed.append(gap)
            part = m.group(0).strip()
            key, val = m.group(1).strip().lower(), m.group(2).strip()
            hit = None
            for field, aliases in LEAD_FIELD_ALIASES.items():
                if any(key == a.lower() or key.endswith(a.lower()) for a in aliases):
                    hit = field
                    break
            if not hit:
                unparsed.append(part)
                pos = m.end()
                continue
            if hit == "lead_date":
                dm = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", val)
                if dm:
                    out[hit] = "%s-%02d-%02d" % (dm.group(1), int(dm.group(2)), int(dm.group(3)))
                else:
                    unparsed.append(part)
            elif hit == "gender":
                out[hit] = "男" if "男" in val else ("女" if "女" in val else val[:10])
            else:
                out[hit] = (out[hit] + " " + val).strip() if out[hit] and hit == "remark" else val
            pos = m.end()
        tail = line[pos:].strip()
        if tail:
            unparsed.append(tail)
    out["_unparsed"] = unparsed
    return out


def _json_default(o):
    if isinstance(o, decimal.Decimal):
        return int(o) if o == int(o) else float(o)
    raise TypeError("Object of type %s is not JSON serializable" % type(o).__name__)


_DB_LOCK = threading.RLock()
_DB_CONN = None


def mysql_config():
    cfg = {}
    if MYSQL_CONFIG_FILE.exists():
        cfg = json.loads(MYSQL_CONFIG_FILE.read_text(encoding="utf-8"))
    return {
        "host": os.environ.get("MYSQL_HOST", cfg.get("host", "127.0.0.1")),
        "port": int(os.environ.get("MYSQL_PORT", cfg.get("port", 3306))),
        "user": os.environ.get("MYSQL_USER", cfg.get("user", "account_admin")),
        "password": os.environ.get("MYSQL_PASSWORD", cfg.get("password", "")),
        "database": os.environ.get("MYSQL_DATABASE", cfg.get("database", "account_admin")),
    }


def to_mysql_sql(sql):
    s = sql.replace("INSERT OR IGNORE INTO", "INSERT IGNORE INTO")
    s = s.replace("INSERT OR REPLACE INTO", "REPLACE INTO")
    out, quote, i = [], None, 0
    while i < len(s):
        ch = s[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(s):
                i += 1
                out.append(s[i])
            elif ch == quote:
                if i + 1 < len(s) and s[i + 1] == quote:
                    i += 1
                    out.append(s[i])
                else:
                    quote = None
        else:
            if ch in ("'", '"', "`"):
                quote = ch
                out.append(ch)
            elif ch == "?":
                out.append("%s")
            else:
                out.append(ch)
        i += 1
    return "".join(out)


class Row(tuple):
    """兼容 sqlite3.Row 的按列名/下标访问。"""

    def __new__(cls, values, names):
        obj = super().__new__(cls, values)
        obj._names = names
        return obj

    def keys(self):
        return self._names

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                idx = self._names.index(key)
            except ValueError:
                raise KeyError(key)
            return super().__getitem__(idx)
        return super().__getitem__(key)

    def get(self, key, default=None):
        try:
            return self[key]
        except (KeyError, IndexError):
            return default

    def __contains__(self, key):
        if isinstance(key, str):
            return key in self._names
        return super().__contains__(key)


class Result:
    def __init__(self, rows, lastrowid=0, rowcount=0):
        self._rows = rows
        self.lastrowid = lastrowid
        self.rowcount = rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def __iter__(self):
        return iter(self._rows)


class MySQLConn:
    def __init__(self):
        self._conn = None

    def connect(self):
        import pymysql
        if self._conn is None:
            cfg = mysql_config()
            self._conn = pymysql.connect(
                host=cfg["host"], port=cfg["port"], user=cfg["user"],
                password=cfg["password"], database=cfg["database"],
                charset="utf8mb4", autocommit=True)
        else:
            try:
                self._conn.ping(reconnect=True)
            except Exception:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
                return self.connect()
        return self._conn

    def execute(self, sql, params=()):
        sql = to_mysql_sql(sql)
        with self.connect().cursor() as cur:
            cur.execute(sql, params)
            names = [d[0] for d in cur.description] if cur.description else []
            rows = [Row(r, names) for r in cur.fetchall()] if names else []
            return Result(rows, cur.lastrowid, cur.rowcount)

    def executescript(self, script):
        for stmt in script.split(";"):
            stmt = stmt.strip()
            if stmt:
                self.execute(stmt)

    def commit(self):
        pass


def db():
    global _DB_CONN
    if _DB_CONN is None:
        _DB_CONN = MySQLConn()
    return _DB_CONN


def table_columns(conn, table):
    return [r[0] for r in conn.execute(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION", (table,)).fetchall()]


def ensure_index(conn, name, table, col, unique=False):
    exists = conn.execute(
        "SELECT 1 FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND INDEX_NAME=%s LIMIT 1", (table, name)).fetchone()
    if not exists:
        conn.execute("CREATE %sINDEX %s ON %s(%s)" % ("UNIQUE " if unique else "", name, table, col))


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
     {"devices": "edit", "notes": "view"}, 1),
    ("卡务组", "负责手机卡与注销卡管理",
     {"sims": "edit", "cancelled": "edit", "notes": "view"}, 2),
    ("微信运营组", "负责微信账号管理",
     {"wechats": "edit"}, 3),
    ("只读观察组", "仅查看业务数据",
     {"devices": "view", "sims": "view", "wechats": "view",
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
            conn.execute(
                "INSERT INTO org_units(parent_id,name,description,sort_order,created_at) VALUES(?,?,?,?,?)",
                (rid, name, desc, order, t))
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


def ensure_departments(conn):
    """首次初始化公司级部门树，并把现有网络部组织与人员挂到「网络部」部门下。"""
    if conn.execute("SELECT 1 FROM departments LIMIT 1").fetchone():
        return
    t = now()
    cid = conn.execute(
        "INSERT INTO departments(parent_id,name,code,level,status,sort_order,created_at,updated_at) "
        "VALUES(NULL,'公司','COMPANY','公司','启用',0,?,?)", (t, t)).lastrowid
    did = conn.execute(
        "INSERT INTO departments(parent_id,name,code,level,status,sort_order,created_at,updated_at) "
        "VALUES(?,'网络部','NETWORK','部门','启用',1,?,?)", (cid, t, t)).lastrowid
    conn.execute("UPDATE org_units SET dept_id=? WHERE parent_id IS NULL", (did,))
    conn.execute("UPDATE employees SET dept_id=? WHERE dept_id IS NULL", (did,))


def sync_dept_orgs(conn):
    """把公司部门树（除「公司」根节点）按原层级镜像为权限组织树的部门/小组节点。

    org_units 中 dept_id 非空的节点由 departments 驱动；
    其余节点是部门/小组下自建的权限组。
    """
    t = now()
    depts = [dict(r) for r in conn.execute(
        "SELECT id, parent_id, name, level, sort_order FROM departments WHERE level<>'公司' ORDER BY sort_order, id").fetchall()]
    by_id = {d["id"]: d for d in depts}
    def depth(d):
        n, k, seen = d, 0, set()
        while n and n["parent_id"] in by_id and n["parent_id"] not in seen and k < 20:
            seen.add(n["parent_id"]); k += 1; n = by_id[n["parent_id"]]
        return k
    depts.sort(key=lambda d: (depth(d), d["sort_order"], d["id"]))
    org_by_dept = {}
    for d in depts:
        parent_org = org_by_dept.get(d["parent_id"]) if d["parent_id"] else None
        row = conn.execute("SELECT id, parent_id, name FROM org_units WHERE dept_id=?", (d["id"],)).fetchone()
        if row:
            if row["name"] != d["name"] or row["parent_id"] != parent_org:
                conn.execute("UPDATE org_units SET name=?, parent_id=? WHERE id=?",
                             (d["name"], parent_org, row["id"]))
            org_by_dept[d["id"]] = row["id"]
        else:
            cur = conn.execute(
                "INSERT INTO org_units(parent_id,dept_id,name,description,sort_order,created_at) VALUES(?,?,?,?,?,?)",
                (parent_org, d["id"], d["name"], "由人员管理部门树同步", d["sort_order"], t))
            org_by_dept[d["id"]] = cur.lastrowid


def legacy_compute_perms(conn, org_id, direct, role_id=None):
    """旧版「角色→组织→个人」继承算法，仅用于一次性迁移到账号独立授权。"""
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
    return {k: (perms.get(k) or "none") for k in PERM_KEYS}


def migrate_admin_permissions(conn):
    """一次性把每个账号当前生效权限固化到 admin_permissions，之后权限只由账号自身决定。"""
    if conn.execute("SELECT 1 FROM sys_meta WHERE k='perms_v2'").fetchone():
        return
    for a in conn.execute("SELECT id, role_id, org_id FROM admins").fetchall():
        role = conn.execute("SELECT code FROM roles WHERE id=?", (a["role_id"],)).fetchone() if a["role_id"] else None
        if role and role["code"] == "super_admin":
            continue
        direct = {r["menu_key"]: r["level"] for r in conn.execute(
            "SELECT menu_key, level FROM admin_permissions WHERE admin_id=?", (a["id"],))}
        perms = legacy_compute_perms(conn, a["org_id"], direct, a["role_id"])
        conn.execute("DELETE FROM admin_permissions WHERE admin_id=?", (a["id"],))
        for k, v in perms.items():
            conn.execute("INSERT INTO admin_permissions(admin_id,menu_key,level) VALUES(?,?,?)", (a["id"], k, v))
    conn.execute("INSERT INTO sys_meta(k,v) VALUES('perms_v2','1')")


def init_schema(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        username VARCHAR(191) NOT NULL UNIQUE,
        salt VARCHAR(191) NOT NULL,
        password_hash VARCHAR(191) NOT NULL,
        created_at VARCHAR(32) NOT NULL,
        last_login VARCHAR(32)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS roles (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        code VARCHAR(191) NOT NULL UNIQUE,
        name VARCHAR(191) NOT NULL,
        description VARCHAR(500) NOT NULL DEFAULT '',
        permissions VARCHAR(4000) NOT NULL DEFAULT '{}',
        `system` INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS org_units (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        parent_id INTEGER,
        dept_id INTEGER,
        name VARCHAR(191) NOT NULL,
        description VARCHAR(500) NOT NULL DEFAULT '',
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS org_permissions (
        org_id INTEGER NOT NULL,
        menu_key VARCHAR(64) NOT NULL,
        level VARCHAR(16) NOT NULL,
        PRIMARY KEY(org_id, menu_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS admin_permissions (
        admin_id INTEGER NOT NULL,
        menu_key VARCHAR(64) NOT NULL,
        level VARCHAR(16) NOT NULL,
        PRIMARY KEY(admin_id, menu_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS sessions (
        token VARCHAR(191) PRIMARY KEY,
        admin_id INTEGER NOT NULL,
        created_at VARCHAR(32) NOT NULL,
        expires_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS devices (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        device_no VARCHAR(255) NOT NULL DEFAULT '', operator VARCHAR(255) NOT NULL DEFAULT '',
        slot1_number VARCHAR(255) NOT NULL DEFAULT '', slot1_carrier VARCHAR(255) NOT NULL DEFAULT '',
        slot1_douyin_uid VARCHAR(255) NOT NULL DEFAULT '', slot1_bind_number VARCHAR(255) NOT NULL DEFAULT '',
        slot1_status VARCHAR(255) NOT NULL DEFAULT '', slot2_number VARCHAR(255) NOT NULL DEFAULT '',
        slot2_carrier VARCHAR(255) NOT NULL DEFAULT '', slot2_douyin_uid VARCHAR(255) NOT NULL DEFAULT '',
        slot2_bind_number VARCHAR(255) NOT NULL DEFAULT '', slot2_status VARCHAR(255) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL, updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS sims (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        card_no VARCHAR(255) NOT NULL DEFAULT '', name VARCHAR(255) NOT NULL DEFAULT '',
        phone VARCHAR(255) NOT NULL DEFAULT '', card_type VARCHAR(255) NOT NULL DEFAULT '',
        usage_status VARCHAR(255) NOT NULL DEFAULT '', douyin_status VARCHAR(255) NOT NULL DEFAULT '',
        bound_apps VARCHAR(1000) NOT NULL DEFAULT '', remark VARCHAR(2000) NOT NULL DEFAULT '',
        carrier VARCHAR(255) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL, updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS wechats (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        operator VARCHAR(255) NOT NULL DEFAULT '', nickname VARCHAR(255) NOT NULL DEFAULT '',
        wechat_id VARCHAR(255) NOT NULL DEFAULT '', password VARCHAR(255) NOT NULL DEFAULT '',
        bind_phone VARCHAR(255) NOT NULL DEFAULT '', real_name VARCHAR(255) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL, updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS notes (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        note_date VARCHAR(32) NOT NULL DEFAULT '', content VARCHAR(2000) NOT NULL DEFAULT '',
        name VARCHAR(255) NOT NULL DEFAULT '', phone VARCHAR(255) NOT NULL DEFAULT '',
        card_type VARCHAR(255) NOT NULL DEFAULT '', usage_status VARCHAR(255) NOT NULL DEFAULT '',
        douyin_status VARCHAR(255) NOT NULL DEFAULT '', bound_apps VARCHAR(1000) NOT NULL DEFAULT '',
        remark VARCHAR(2000) NOT NULL DEFAULT '', carrier VARCHAR(255) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL, updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS cancelled (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        phone VARCHAR(255) NOT NULL DEFAULT '', remark VARCHAR(2000) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS reports (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        remark VARCHAR(2000) NOT NULL DEFAULT '', files VARCHAR(4000) NOT NULL DEFAULT '[]',
        username VARCHAR(191) NOT NULL DEFAULT '',
        review_status VARCHAR(32) NOT NULL DEFAULT 'pending', review_note VARCHAR(2000) NOT NULL DEFAULT '',
        reviewed_by VARCHAR(191) NOT NULL DEFAULT '', reviewed_at VARCHAR(32) NOT NULL DEFAULT '',
        assigned_to VARCHAR(191) NOT NULL DEFAULT '', assigned_by VARCHAR(191) NOT NULL DEFAULT '',
        assigned_at VARCHAR(32) NOT NULL DEFAULT '',
        contact VARCHAR(191) NOT NULL DEFAULT '', uid VARCHAR(191) NOT NULL DEFAULT '',
        source VARCHAR(255) NOT NULL DEFAULT '', gender VARCHAR(64) NOT NULL DEFAULT '',
        ip_region VARCHAR(255) NOT NULL DEFAULT '', situation VARCHAR(2000) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL, updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        lead_date VARCHAR(64) NOT NULL DEFAULT '', contact VARCHAR(191) NOT NULL DEFAULT '',
        source VARCHAR(255) NOT NULL DEFAULT '', uid VARCHAR(191) NOT NULL DEFAULT '',
        interceptor VARCHAR(255) NOT NULL DEFAULT '', gender VARCHAR(64) NOT NULL DEFAULT '',
        ip_region VARCHAR(255) NOT NULL DEFAULT '', situation VARCHAR(2000) NOT NULL DEFAULT '',
        dock_person VARCHAR(255) NOT NULL DEFAULT '', status VARCHAR(255) NOT NULL DEFAULT '',
        remark VARCHAR(2000) NOT NULL DEFAULT '', created_by VARCHAR(191) NOT NULL DEFAULT '',
        source_report_id INTEGER,
        created_at VARCHAR(32) NOT NULL, updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS employees (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        name VARCHAR(191) NOT NULL DEFAULT '',
        employee_no VARCHAR(64) NOT NULL DEFAULT '',
        org_id INTEGER,
        dept_id INTEGER,
        position VARCHAR(191) NOT NULL DEFAULT '',
        phone VARCHAR(64) NOT NULL DEFAULT '',
        status VARCHAR(32) NOT NULL DEFAULT '在职',
        hire_date VARCHAR(32) NOT NULL DEFAULT '',
        leave_date VARCHAR(32) NOT NULL DEFAULT '',
        remark VARCHAR(2000) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL, updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS departments (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        parent_id INTEGER,
        name VARCHAR(191) NOT NULL,
        code VARCHAR(64) NOT NULL DEFAULT '',
        level VARCHAR(32) NOT NULL DEFAULT '部门',
        status VARCHAR(32) NOT NULL DEFAULT '启用',
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(32) NOT NULL, updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS group_daily_targets (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        dept_id INTEGER NOT NULL,
        target_date VARCHAR(16) NOT NULL,
        target_count INTEGER NOT NULL DEFAULT 0,
        set_by VARCHAR(191) NOT NULL DEFAULT '',
        set_by_name VARCHAR(191) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL,
        updated_at VARCHAR(32) NOT NULL,
        UNIQUE(dept_id, target_date)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS screen_sign_orders (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        customer VARCHAR(191) NOT NULL DEFAULT '',
        amount VARCHAR(64) NOT NULL DEFAULT '',
        owner VARCHAR(191) NOT NULL DEFAULT '',
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(32) NOT NULL,
        updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS screen_visits (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        customer VARCHAR(191) NOT NULL DEFAULT '',
        visit_time VARCHAR(64) NOT NULL DEFAULT '',
        source VARCHAR(191) NOT NULL DEFAULT '',
        receiver VARCHAR(191) NOT NULL DEFAULT '',
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(32) NOT NULL,
        updated_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS options (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        category VARCHAR(191) NOT NULL, value VARCHAR(191) NOT NULL,
        sort_order INTEGER NOT NULL DEFAULT 0,
        UNIQUE(category, value)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        admin VARCHAR(191) NOT NULL, action VARCHAR(64) NOT NULL, entity VARCHAR(64) NOT NULL,
        entity_id VARCHAR(64) NOT NULL DEFAULT '', detail VARCHAR(2000) NOT NULL DEFAULT '',
        created_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS sys_meta (
        k VARCHAR(64) PRIMARY KEY, v VARCHAR(191) NOT NULL DEFAULT ''
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTO_INCREMENT,
        recipient VARCHAR(191) NOT NULL,
        ntype VARCHAR(32) NOT NULL DEFAULT '',
        title VARCHAR(191) NOT NULL DEFAULT '',
        content VARCHAR(500) NOT NULL DEFAULT '',
        report_id INTEGER,
        is_read INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(32) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """)
    for tbl in TRASH_TABLES:
        cols = table_columns(conn, tbl)
        if "deleted_at" not in cols:
            conn.execute("ALTER TABLE %s ADD COLUMN deleted_at VARCHAR(32)" % tbl)
        if "deleted_by" not in cols:
            conn.execute("ALTER TABLE %s ADD COLUMN deleted_by VARCHAR(191) NOT NULL DEFAULT ''" % tbl)
        ensure_index(conn, "idx_%s_deleted" % tbl, tbl, "deleted_at")
    ensure_index(conn, "idx_notifications_recipient", "notifications", "recipient")
    ensure_index(conn, "idx_notifications_read", "notifications", "is_read")
    ensure_index(conn, "idx_leads_date", "leads", "lead_date")
    ensure_index(conn, "idx_leads_contact", "leads", "contact")
    ensure_index(conn, "idx_employees_no", "employees", "employee_no")
    ensure_index(conn, "idx_employees_org", "employees", "org_id")
    ensure_index(conn, "idx_employees_status", "employees", "status")
    emp_cols = table_columns(conn, "employees")
    if "dept_id" not in emp_cols:
        conn.execute("ALTER TABLE employees ADD COLUMN dept_id INTEGER")
    if "role_in_dept" not in emp_cols:
        conn.execute("ALTER TABLE employees ADD COLUMN role_in_dept VARCHAR(64) NOT NULL DEFAULT ''")
    for i, v in enumerate(("组长", "组员")):
        conn.execute("INSERT OR IGNORE INTO options(category,value,sort_order) VALUES('角色身份',?,?)", (v, i))
    org_cols = table_columns(conn, "org_units")
    if "dept_id" not in org_cols:
        conn.execute("ALTER TABLE org_units ADD COLUMN dept_id INTEGER")
    ensure_index(conn, "idx_employees_dept", "employees", "dept_id")
    ensure_index(conn, "idx_departments_parent", "departments", "parent_id")
    ensure_index(conn, "idx_departments_code", "departments", "code")
    sign_cols = table_columns(conn, "screen_sign_orders")
    if "source" not in sign_cols:
        conn.execute("ALTER TABLE screen_sign_orders ADD COLUMN source VARCHAR(191) NOT NULL DEFAULT ''")
    visit_cols = table_columns(conn, "screen_visits")
    if "source" not in visit_cols:
        conn.execute("ALTER TABLE screen_visits ADD COLUMN source VARCHAR(191) NOT NULL DEFAULT ''")
    # 把旧版「HH:MM」到访时间一次性转成当日日期（YYYY-MM-DD）
    today_str = datetime.now().strftime("%Y-%m-%d")
    for r in conn.execute("SELECT id, visit_time FROM screen_visits").fetchall():
        if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", str(r["visit_time"] or "").strip()):
            conn.execute("UPDATE screen_visits SET visit_time=? WHERE id=?", (today_str, r["id"]))
    # 首次运行把原大屏底部的静态签单 / 到访示例迁入数据库，之后完全由后台维护
    for root, defaults in (("screen-signs", DEFAULT_SIGN_ORDERS), ("screen-visits", DEFAULT_VISITS)):
        cfg = SCREEN_LIST_CONFIG[root]
        tbl = cfg["table"]
        if not conn.execute("SELECT 1 FROM %s LIMIT 1" % tbl).fetchone():
            t = now()
            for i, vals in enumerate(defaults):
                cols = ", ".join(f[0] for f in cfg["fields"]) + ", sort_order, created_at, updated_at"
                marks = ", ".join(["?"] * (len(cfg["fields"]) + 3))
                conn.execute("INSERT INTO %s(%s) VALUES(%s)" % (tbl, cols, marks),
                             tuple(vals) + (i, t, t))
        if not conn.execute("SELECT 1 FROM sys_meta WHERE k=?", (cfg["title_key"],)).fetchone():
            conn.execute("INSERT INTO sys_meta(k,v) VALUES(?,?)", (cfg["title_key"], cfg["default_title"]))
    admin_cols = table_columns(conn, "admins")
    if "employee_id" not in admin_cols:
        conn.execute("ALTER TABLE admins ADD COLUMN employee_id INTEGER")
    ensure_index(conn, "uq_admins_employee", "admins", "employee_id", unique=True)
    if "role_id" not in admin_cols:
        conn.execute("ALTER TABLE admins ADD COLUMN role_id INTEGER")
    if "org_id" not in admin_cols:
        conn.execute("ALTER TABLE admins ADD COLUMN org_id INTEGER")
    if "plain_password" not in admin_cols:
        conn.execute("ALTER TABLE admins ADD COLUMN plain_password VARCHAR(500)")
    cancelled_cols = table_columns(conn, "cancelled")
    if "remark" not in cancelled_cols:
        conn.execute("ALTER TABLE cancelled ADD COLUMN remark VARCHAR(2000) NOT NULL DEFAULT ''")
    report_cols = table_columns(conn, "reports")
    for col, ddl in (("review_status", "VARCHAR(32) NOT NULL DEFAULT 'pending'"),
                     ("review_note", "VARCHAR(2000) NOT NULL DEFAULT ''"),
                     ("reviewed_by", "VARCHAR(191) NOT NULL DEFAULT ''"),
                     ("reviewed_at", "VARCHAR(32) NOT NULL DEFAULT ''"),
                     ("assigned_to", "VARCHAR(191) NOT NULL DEFAULT ''"),
                     ("assigned_by", "VARCHAR(191) NOT NULL DEFAULT ''"),
                     ("assigned_at", "VARCHAR(32) NOT NULL DEFAULT ''"),
                     ("contact", "VARCHAR(191) NOT NULL DEFAULT ''"),
                     ("uid", "VARCHAR(191) NOT NULL DEFAULT ''"),
                     ("source", "VARCHAR(255) NOT NULL DEFAULT ''"),
                     ("gender", "VARCHAR(64) NOT NULL DEFAULT ''"),
                     ("ip_region", "VARCHAR(255) NOT NULL DEFAULT ''"),
                     ("situation", "VARCHAR(2000) NOT NULL DEFAULT ''")):
        if col not in report_cols:
            conn.execute("ALTER TABLE reports ADD COLUMN %s %s" % (col, ddl))
    lead_cols = table_columns(conn, "leads")
    if "source_report_id" not in lead_cols:
        conn.execute("ALTER TABLE leads ADD COLUMN source_report_id INTEGER")
    ensure_index(conn, "uq_leads_source_report", "leads", "source_report_id", unique=True)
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
        if "leads" not in perms:
            perms["leads"] = "edit" if r["code"] == "super_admin" else "none"
            changed = True
        if "lookup" not in perms:
            perms["lookup"] = "edit" if r["code"] in ("super_admin", "operator") else "none"
            changed = True
        if "employees" not in perms:
            perms["employees"] = "edit" if r["code"] == "super_admin" else ("view" if r["code"] == "operator" else "none")
            changed = True
        if "departments" not in perms:
            perms["departments"] = "edit" if r["code"] == "super_admin" else ("view" if r["code"] == "operator" else "none")
            changed = True
        if changed:
            conn.execute("UPDATE roles SET permissions=? WHERE id=?",
                         (json.dumps(perms, ensure_ascii=False), r["id"]))
    for uname, pw in ((DEFAULT_ADMIN, DEFAULT_PASSWORD), ("readonly", "readonly123")):
        conn.execute("UPDATE admins SET plain_password=? WHERE username=? AND plain_password IS NULL",
                     (encrypt_pw(pw), uname))
    for code, (name, desc, perms) in DEFAULT_ROLES.items():
        if not conn.execute("SELECT 1 FROM roles WHERE code=?", (code,)).fetchone():
            conn.execute("INSERT INTO roles(code,name,description,permissions,`system`,created_at) VALUES(?,?,?,?,1,?)",
                         (code, name, desc, json.dumps(perms, ensure_ascii=False), now()))
    super_id = conn.execute("SELECT id FROM roles WHERE code='super_admin'").fetchone()["id"]
    conn.execute("UPDATE admins SET role_id=? WHERE role_id IS NULL", (super_id,))
    org_id = ensure_org_tree(conn)
    ensure_departments(conn)
    sync_dept_orgs(conn)
    migrate_admin_permissions(conn)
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


def notify(conn, recipient, ntype, title, content="", report_id=None):
    if not recipient:
        return
    conn.execute(
        "INSERT INTO notifications(recipient,ntype,title,content,report_id,is_read,created_at) VALUES(?,?,?,?,?,0,?)",
        (recipient, ntype, title, content, report_id, now()))


def notify_super_admins(conn, exclude="", ntype="", title="", content="", report_id=None):
    rows = conn.execute(
        "SELECT DISTINCT a.username FROM admins a JOIN roles r ON r.id=a.role_id "
        "WHERE r.code='super_admin'").fetchall()
    for r in rows:
        if r["username"] != exclude:
            notify(conn, r["username"], ntype, title, content, report_id)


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
        body = json.dumps(obj, ensure_ascii=False, default=_json_default).encode("utf-8")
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

    def compute_perms(self, conn, direct, role_id=None):
        """权限只由账号自身菜单树决定，不再继承组织或角色；角色仅作新建账号模板。"""
        role = conn.execute("SELECT code FROM roles WHERE id=?", (role_id,)).fetchone() if role_id else None
        if role and role["code"] == "super_admin":
            return {k: "edit" for k in PERM_KEYS}
        perms = {k: "none" for k in PERM_KEYS}
        for k, v in (direct or {}).items():
            if k in PERM_KEYS and v in ("view", "edit", "none"):
                perms[k] = v
        return perms

    def resolve_permissions(self, conn, row):
        return self.compute_perms(conn, self.direct_permissions(conn, row["id"]), row["role_id"])

    def direct_permissions(self, conn, admin_id):
        return {r["menu_key"]: r["level"] for r in conn.execute(
            "SELECT menu_key, level FROM admin_permissions WHERE admin_id=?", (admin_id,))}

    def ensure_self_keeps_users(self, conn, admin, direct_override=None, role_id=None):
        if admin["is_super"]:
            return
        direct = direct_override if direct_override is not None else self.direct_permissions(conn, admin["id"])
        perms = self.compute_perms(conn, direct, admin["role_id"] if role_id is None else role_id)
        if not perms.get("users"):
            raise APIError(400, "不能移除当前账号自身的「账号管理」权限")

    def require_editable_target(self, conn, admin, uid):
        target = conn.execute(
            "SELECT a.username, r.code FROM admins a LEFT JOIN roles r ON r.id=a.role_id WHERE a.id=?", (uid,)
        ).fetchone()
        if not target:
            raise APIError(404, "管理员不存在")
        if target["code"] == "super_admin" and not admin["is_super"]:
            raise APIError(403, "只有超级管理员可以修改超级管理员账号")
        return target

    def admin_info(self, conn, row, include_plain=False):
        role = conn.execute("SELECT code, name FROM roles WHERE id=?",
                            (row["role_id"],)).fetchone() if row["role_id"] else None
        is_super = bool(role and role["code"] == "super_admin")
        org = conn.execute("SELECT name FROM org_units WHERE id=?",
                           (row["org_id"],)).fetchone() if row["org_id"] else None
        emp = conn.execute("SELECT name, role_in_dept FROM employees WHERE id=?",
                           (row["employee_id"],)).fetchone() if row["employee_id"] else None
        perms = {k: "edit" for k in PERM_KEYS} if is_super else self.resolve_permissions(conn, row)
        info = {
            "id": row["id"], "username": row["username"], "role_id": row["role_id"],
            "role_code": role["code"] if role else "",
            "role_name": role["name"] if role else "未分配角色",
            "org_id": row["org_id"], "org_name": org["name"] if org else "未分配组织",
            "employee_id": row["employee_id"], "employee_name": emp["name"] if emp else "",
            "is_group_leader": bool(emp and emp["role_in_dept"] == "组长"),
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
            """SELECT a.id, a.username, a.role_id, a.org_id, a.employee_id FROM sessions s JOIN admins a ON a.id=s.admin_id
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
        if not p or p == "none":
            raise APIError(403, "当前账号没有「%s」的访问权限" % PERM_NAMES.get(key, key))
        if level == "edit" and p != "edit":
            raise APIError(403, "当前账号对「%s」只有只读权限" % PERM_NAMES.get(key, key))

    @staticmethod
    def clean(val, max_len=500):
        if val is None:
            return ""
        s = str(val).replace("\x00", "").strip()
        return s[:max_len]

    def soft_delete(self, conn, admin, table, rid, label, detail=""):
        cur = conn.execute(
            "UPDATE %s SET deleted_at=?, deleted_by=? WHERE id=? AND deleted_at IS NULL" % table,
            (now(), admin["username"], rid))
        if not cur.rowcount:
            raise APIError(404, "记录不存在或已删除")
        audit(conn, admin["username"], "删除", label, rid, detail)
        conn.commit()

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
            self.send_json({"ok": False, "error": "服务器处理失败（500），请稍后重试或联系管理员"}, 500)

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
            self.send_json({"ok": False, "error": "服务器处理失败（500），请稍后重试或联系管理员"}, 500)

    def dispatch(self, method):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = self.query()
        if path.startswith("/api/"):
            with _DB_LOCK:
                return self.api(db(), method, path, q)
        if method != "GET":
            raise APIError(405, "方法不允许")
        rel = "screen.html" if path == "/screen" else (path.lstrip("/") or "index.html")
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

        if root == "screen" and sub == "public" and method == "GET":
            return self.send_json(self.screen_data(conn, {
                "username": "", "employee_id": None, "employee_name": "", "is_super": False}))

        admin = self.require_admin(conn)

        if root == "bootstrap" and method == "GET":
            return self.send_json({"ok": True, "user": admin, "options": self.get_options(conn),
                                   "defaults": {"admin": DEFAULT_ADMIN}, "perm_names": PERM_NAMES})
        if root == "nav-counts" and method == "GET":
            return self.send_json({"ok": True, "counts": self.nav_counts(conn)})
        if root == "screen":
            if method == "GET" and not sub:
                return self.send_json(self.screen_data(conn, admin))
            if method == "POST" and sub == "target":
                return self.set_screen_target(conn, admin)
            raise APIError(405, "方法不允许")
        if root in SCREEN_LIST_CONFIG:
            cfg = SCREEN_LIST_CONFIG[root]
            self.require_perm(admin, cfg["perm"], "view" if method == "GET" else "edit")
            return self.screen_list_api(conn, method, admin, root, sub)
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
            return self.review_api(conn, method, admin, sub, sub2, q)
        if root == "leads":
            if not admin["is_super"]:
                raise APIError(403, "仅超级管理员可查看并维护客资信息")
            return self.leads_api(conn, method, admin, sub, q)
        if root == "lookup":
            self.require_perm(admin, "lookup", "view" if method == "GET" else "edit")
            if method == "GET":
                return self.lookup_api(conn, admin, q)
            raise APIError(405, "方法不允许")
        if root == "logs" and method == "GET":
            self.require_perm(admin, "logs")
            rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
                                (min(int(q.get("limit", 100)), 500),)).fetchall()
            return self.send_json({"ok": True, "rows": [dict(r) for r in rows]})
        if root == "trash":
            return self.trash_api(conn, method, admin, sub, sub2, q)
        if root == "notifications":
            return self.notifications_api(conn, method, admin, sub, q)
        if root == "departments":
            # 部门树已并入「人员管理」页面，人员管理权限同样可读写部门树
            levels = ("view", "edit") if method == "GET" else ("edit",)
            if not any(admin["permissions"].get(k) in levels for k in ("departments", "employees")):
                msg = ("当前账号对「%s」只有只读权限" % PERM_NAMES["employees"]) \
                    if admin["permissions"].get("employees") == "view" \
                    else ("当前账号没有「%s」的访问权限" % PERM_NAMES["employees"])
                raise APIError(403, msg)
            return self.departments_api(conn, method, admin, sub)
        if root == "employees":
            self.require_perm(admin, "employees", "view" if method == "GET" else "edit")
            return self.employees_api(conn, method, admin, sub)
        if root == "admins":
            self.require_perm(admin, "users", "view" if method == "GET" else "edit")
            return self.admins_api(conn, method, admin, sub, sub2)
        if root == "org":
            self.require_perm(admin, "users", "view" if method == "GET" else "edit")
            return self.org_api(conn, method, admin, sub, sub2)
        if root == "roles":
            self.require_perm(admin, "users", "view" if method == "GET" else "edit")
            return self.roles_api(conn, method, admin, sub)
        if root == "mail-config":
            return self.mail_config_api(conn, method, admin, sub)
        if root == "settings" and sub == "password" and method == "POST":
            return self.change_password(conn, admin)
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
            dept_levels = {r["id"]: r["level"] for r in conn.execute("SELECT id, level FROM departments")}
            for oid, node in nodes.items():
                node["dept_level"] = dept_levels.get(node["dept_id"], "") if node["dept_id"] else ""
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
                raise APIError(400, "权限组名称不能为空")
            if not parent_id:
                raise APIError(400, "请在具体部门下新增权限组，不能直接新增顶层组织")
            parent = conn.execute("SELECT id, dept_id, parent_id FROM org_units WHERE id=?", (parent_id,)).fetchone()
            if not parent:
                raise APIError(400, "上级部门不存在")
            if parent["dept_id"] is None:
                raise APIError(400, "只能在部门下新增权限组，组下不可再建下级")
            d = conn.execute("SELECT level FROM departments WHERE id=?", (parent["dept_id"],)).fetchone()
            if d and d["level"] == "小组":
                raise APIError(400, "小组为最末级，不能在小组下新增权限组")
            if parent_id is None:
                order = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM org_units WHERE parent_id IS NULL").fetchone()[0]
            else:
                order = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM org_units WHERE parent_id=?",
                                     (parent_id,)).fetchone()[0]
            cur = conn.execute("INSERT INTO org_units(parent_id,name,description,sort_order,created_at) VALUES(?,?,?,?,?)",
                               (parent_id, name, desc, order, now()))
            audit(conn, admin["username"], "新增权限组", "org", cur.lastrowid, name)
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub and sub2 == "permissions":
            raise APIError(405, "组织不再参与授权，请在「账号管理」中给账号单独授权")
        if method == "PUT" and sub:
            oid = int(sub)
            row = conn.execute("SELECT * FROM org_units WHERE id=?", (oid,)).fetchone()
            if not row:
                raise APIError(404, "组织不存在")
            if row["dept_id"] is not None:
                raise APIError(400, "部门节点由人员管理部门树同步，请在人员管理中改名或调整")
            body = self.read_json()
            name = self.clean(body.get("name", row["name"]), 60)
            desc = self.clean(body.get("description", row["description"]), 200)
            parent_id = int(body["parent_id"] or 0) or None if "parent_id" in body else row["parent_id"]
            if not parent_id:
                raise APIError(400, "权限组必须挂在某个部门下")
            parent = conn.execute("SELECT id, dept_id, parent_id FROM org_units WHERE id=?", (parent_id,)).fetchone()
            if not parent:
                raise APIError(400, "上级部门不存在")
            if parent["dept_id"] is None:
                raise APIError(400, "权限组只能挂在部门节点下")
            d = conn.execute("SELECT level FROM departments WHERE id=?", (parent["dept_id"],)).fetchone()
            if d and d["level"] == "小组":
                raise APIError(400, "小组为最末级，不能在小组下挂权限组")
            conn.execute("UPDATE org_units SET name=?, description=?, parent_id=? WHERE id=?",
                         (name, desc, parent_id, oid))
            audit(conn, admin["username"], "编辑权限组", "org", oid, name)
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            oid = int(sub)
            row = conn.execute("SELECT * FROM org_units WHERE id=?", (oid,)).fetchone()
            if not row:
                raise APIError(404, "组织不存在")
            if row["dept_id"] is not None:
                raise APIError(400, "部门节点由人员管理部门树同步，请在人员管理中删除")
            if conn.execute("SELECT 1 FROM org_units WHERE parent_id=?", (oid,)).fetchone():
                raise APIError(400, "请先删除或移走下级组织")
            if conn.execute("SELECT 1 FROM admins WHERE org_id=?", (oid,)).fetchone():
                raise APIError(400, "该组织下还有账号，请先调整归属")
            conn.execute("DELETE FROM org_permissions WHERE org_id=?", (oid,))
            conn.execute("DELETE FROM org_units WHERE id=?", (oid,))
            audit(conn, admin["username"], "删除权限组", "org", oid, row["name"])
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def roles_api(self, conn, method, admin, sub):
        if method == "GET" and not sub:
            rows = conn.execute("SELECT * FROM roles ORDER BY `system` DESC, id").fetchall()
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
                "INSERT INTO roles(code,name,description,permissions,`system`,created_at) VALUES(?,?,?,?,0,?)",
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

    def departments_api(self, conn, method, admin, sub):
        fields = ("name", "parent_id", "code", "level", "status", "sort_order")
        levels = ("公司", "事业部", "部门", "小组")
        level_order = {v: i for i, v in enumerate(levels)}
        if method == "GET" and not sub:
            nodes = {r["id"]: dict(r) for r in conn.execute(
                "SELECT * FROM departments ORDER BY sort_order, id")}
            counts = {r[0]: r[1] for r in conn.execute(
                "SELECT dept_id, COUNT(*) FROM employees GROUP BY dept_id")}
            for did, node in nodes.items():
                node["employee_count"] = counts.get(did, 0)
            children = {}
            for did, node in nodes.items():
                children.setdefault(node["parent_id"], []).append(did)
            def build(pid):
                return [{**nodes[did], "children": build(did)} for did in children.get(pid, [])]
            return self.send_json({"ok": True, "tree": build(None), "nodes": list(nodes.values()),
                                   "levels": list(levels), "statuses": ["启用", "停用"]})

        def payload():
            body = self.read_json()
            data = {
                "name": self.clean(body.get("name", ""), 100),
                "parent_id": int(body.get("parent_id") or 0) or None,
                "code": self.clean(body.get("code", ""), 64),
                "level": self.clean(body.get("level", ""), 32) or "部门",
                "status": self.clean(body.get("status", ""), 32) or "启用",
                "sort_order": int(body.get("sort_order") or 0),
            }
            if not data["name"]:
                raise APIError(400, "部门名称不能为空")
            if data["level"] not in level_order:
                raise APIError(400, "部门层级不合法")
            if data["status"] not in ("启用", "停用"):
                raise APIError(400, "部门状态不合法")
            if data["parent_id"]:
                if data["parent_id"] == int(sub or 0):
                    raise APIError(400, "上级部门无效")
                parent = conn.execute("SELECT level FROM departments WHERE id=?", (data["parent_id"],)).fetchone()
                if not parent:
                    raise APIError(400, "上级部门不存在")
                if parent["level"] == "小组":
                    raise APIError(400, "小组为最末级，不能再新增下级")
                if level_order[data["level"]] <= level_order[parent["level"]]:
                    raise APIError(400, "下级层级必须低于上级部门")
                cur, seen = data["parent_id"], set()
                while cur and cur not in seen:
                    if int(sub or 0) and cur == int(sub):
                        raise APIError(400, "不能将部门移动到自身下级")
                    seen.add(cur)
                    p = conn.execute("SELECT parent_id FROM departments WHERE id=?", (cur,)).fetchone()
                    cur = p["parent_id"] if p else None
            elif data["level"] != "公司":
                raise APIError(400, "顶层部门层级只能为公司")
            if data["code"]:
                dup = conn.execute("SELECT id FROM departments WHERE code=?", (data["code"],)).fetchone()
                if dup and str(dup["id"]) != str(sub):
                    raise APIError(400, "部门编码已存在")
            return data

        if method == "POST" and not sub:
            data = payload()
            t = now()
            cur = conn.execute(
                "INSERT INTO departments(%s,created_at,updated_at) VALUES(%s)" %
                (",".join(fields), ",".join(["?"] * (len(fields) + 2))),
                tuple(data[f] for f in fields) + (t, t))
            sync_dept_orgs(conn)
            audit(conn, admin["username"], "新增部门", "departments", cur.lastrowid, data["name"])
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub:
            if not conn.execute("SELECT 1 FROM departments WHERE id=?", (int(sub),)).fetchone():
                raise APIError(404, "部门不存在")
            data = payload()
            if data["level"] == "小组" and conn.execute(
                    "SELECT 1 FROM departments WHERE parent_id=?", (int(sub),)).fetchone():
                raise APIError(400, "该部门下已有下级部门，不能改为小组层级")
            org = conn.execute("SELECT id FROM org_units WHERE dept_id=?", (int(sub),)).fetchone()
            if data["level"] == "公司" and org:
                oid = org["id"]
                if conn.execute("SELECT 1 FROM org_units WHERE parent_id=?", (oid,)).fetchone() \
                        or conn.execute("SELECT 1 FROM admins WHERE org_id=?", (oid,)).fetchone():
                    raise APIError(400, "该部门在权限组织树中已有下属组或账号，不能改为公司层级")
                conn.execute("DELETE FROM org_permissions WHERE org_id=?", (oid,))
                conn.execute("DELETE FROM org_units WHERE id=?", (oid,))
            conn.execute("UPDATE departments SET %s, updated_at=? WHERE id=?" %
                         ",".join(f + "=?" for f in fields),
                         tuple(data[f] for f in fields) + (now(), int(sub)))
            sync_dept_orgs(conn)
            audit(conn, admin["username"], "编辑部门", "departments", sub, data["name"])
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            did = int(sub)
            row = conn.execute("SELECT id, name FROM departments WHERE id=?", (did,)).fetchone()
            if not row:
                raise APIError(404, "部门不存在")
            if conn.execute("SELECT 1 FROM departments WHERE parent_id=?", (did,)).fetchone():
                raise APIError(400, "请先删除或移走下级部门")
            cnt = conn.execute("SELECT COUNT(*) FROM employees WHERE dept_id=?", (did,)).fetchone()[0]
            if cnt:
                raise APIError(400, "该部门下还有 %d 名人员，请先调整其所属部门" % cnt)
            org = conn.execute("SELECT id FROM org_units WHERE dept_id=?", (did,)).fetchone()
            if org:
                oid = org["id"]
                if conn.execute("SELECT 1 FROM org_units WHERE parent_id=?", (oid,)).fetchone():
                    raise APIError(400, "该部门在权限组织树中还有下属组，请先移走或删除")
                if conn.execute("SELECT 1 FROM admins WHERE org_id=?", (oid,)).fetchone():
                    raise APIError(400, "该部门在权限组织树中还有账号，请先调整其归属")
                conn.execute("DELETE FROM org_permissions WHERE org_id=?", (oid,))
                conn.execute("DELETE FROM org_units WHERE id=?", (oid,))
            conn.execute("DELETE FROM departments WHERE id=?", (did,))
            audit(conn, admin["username"], "删除部门", "departments", did, row["name"])
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def employees_api(self, conn, method, admin, sub):
        fields = ("name", "employee_no", "org_id", "dept_id", "role_in_dept", "position", "phone",
                  "status", "hire_date", "leave_date", "remark")
        if method == "GET" and not sub:
            q = self.clean(self.query().get("q", ""), 100)
            org_id = int(self.query().get("org_id") or 0)
            dept_id = int(self.query().get("dept_id") or 0)
            role_in_dept = self.clean(self.query().get("role_in_dept", ""), 32)
            status = self.clean(self.query().get("status", ""), 32)
            try:
                page = max(1, int(self.query().get("page", 1)))
                page_size = min(100, max(1, int(self.query().get("page_size", 20))))
            except ValueError:
                page, page_size = 1, 20
            where, args = [], []
            if q:
                where.append("(e.name LIKE ? OR e.employee_no LIKE ? OR e.phone LIKE ? OR e.position LIKE ? OR e.role_in_dept LIKE ?)")
                args += ["%" + q + "%"] * 5
            if org_id:
                ids = {org_id}
                changed = True
                while changed:
                    changed = False
                    for oid, pid in conn.execute("SELECT id, parent_id FROM org_units").fetchall():
                        if pid in ids and oid not in ids:
                            ids.add(oid)
                            changed = True
                where.append("e.org_id IN (%s)" % ",".join(["?"] * len(ids)))
                args += list(ids)
            if dept_id:
                ids = {dept_id}
                changed = True
                while changed:
                    changed = False
                    for did, pid in conn.execute("SELECT id, parent_id FROM departments").fetchall():
                        if pid in ids and did not in ids:
                            ids.add(did)
                            changed = True
                where.append("e.dept_id IN (%s)" % ",".join(["?"] * len(ids)))
                args += list(ids)
            if role_in_dept:
                where.append("e.role_in_dept=?")
                args.append(role_in_dept)
            if status:
                where.append("e.status=?")
                args.append(status)
            clause = (" WHERE " + " AND ".join(where)) if where else ""
            total = conn.execute("SELECT COUNT(*) FROM employees e" + clause, args).fetchone()[0]
            rows = conn.execute(
                "SELECT e.*, o.name AS org_name, d.name AS dept_name, "
                "(SELECT a.username FROM admins a WHERE a.employee_id=e.id LIMIT 1) AS admin_username "
                "FROM employees e LEFT JOIN org_units o ON o.id=e.org_id "
                "LEFT JOIN departments d ON d.id=e.dept_id" + clause +
                " ORDER BY e.status ASC, e.dept_id, e.employee_no, e.id LIMIT ? OFFSET ?",
                args + [page_size, (page - 1) * page_size]).fetchall()
            orgs = [dict(r) for r in conn.execute(
                "SELECT id, name, parent_id FROM org_units ORDER BY sort_order, id")]
            departments = [dict(r) for r in conn.execute(
                "SELECT id, name, parent_id, code, level, status, sort_order FROM departments ORDER BY sort_order, id")]
            return self.send_json({"ok": True, "rows": [dict(r) for r in rows],
                                   "total": total, "page": page, "page_size": page_size,
                                   "orgs": orgs, "departments": departments, "statuses": ["在职", "离职"]})

        def payload():
            body = self.read_json()
            data = {f: self.clean(body.get(f, ""), 2000 if f == "remark" else 191) for f in fields}
            if not data["name"]:
                raise APIError(400, "姓名不能为空")
            data["org_id"] = int(body.get("org_id") or 0) or None
            if data["org_id"] and not conn.execute(
                    "SELECT 1 FROM org_units WHERE id=?", (data["org_id"],)).fetchone():
                raise APIError(400, "所属组织不存在")
            data["dept_id"] = int(body.get("dept_id") or 0) or None
            if data["dept_id"] and not conn.execute(
                    "SELECT 1 FROM departments WHERE id=?", (data["dept_id"],)).fetchone():
                raise APIError(400, "所属部门不存在")
            data["status"] = data["status"] or "在职"
            if data["status"] not in ("在职", "离职"):
                raise APIError(400, "状态只能是在职或离职")
            for d in ("hire_date", "leave_date"):
                if data[d] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data[d]):
                    raise APIError(400, "日期格式应为 YYYY-MM-DD")
            if data["employee_no"]:
                dup = conn.execute("SELECT id FROM employees WHERE employee_no=?", (data["employee_no"],)).fetchone()
                if dup and str(dup["id"]) != str(sub):
                    raise APIError(400, "工号已存在")
            return data

        if method == "POST" and not sub:
            data = payload()
            t = now()
            cur = conn.execute(
                "INSERT INTO employees(%s,created_at,updated_at) VALUES(%s)" %
                (",".join(fields), ",".join(["?"] * (len(fields) + 2))),
                tuple(data[f] for f in fields) + (t, t))
            audit(conn, admin["username"], "新增人员", "employees", cur.lastrowid,
                  data["name"] + (" · " + data["employee_no"] if data["employee_no"] else ""))
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub:
            row = conn.execute("SELECT * FROM employees WHERE id=?", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "人员不存在")
            data = payload()
            conn.execute("UPDATE employees SET %s, updated_at=? WHERE id=?" %
                         ",".join(f + "=?" for f in fields),
                         tuple(data[f] for f in fields) + (now(), int(sub)))
            audit(conn, admin["username"], "编辑人员", "employees", sub, data["name"])
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            row = conn.execute("SELECT id, name FROM employees WHERE id=?", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "人员不存在")
            linked = conn.execute("SELECT username FROM admins WHERE employee_id=? LIMIT 1", (int(sub),)).fetchone()
            if linked:
                raise APIError(400, "该人员已关联后台账号「%s」，请先在账号管理中解除关联" % linked["username"])
            conn.execute("DELETE FROM employees WHERE id=?", (int(sub),))
            audit(conn, admin["username"], "删除人员", "employees", sub, row["name"])
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def _employee_id(self, conn, body, admin_id=None):
        if "employee_id" not in body:
            return None
        val = body.get("employee_id")
        eid = int(val) if val not in (None, "") else None
        if eid:
            if not conn.execute("SELECT 1 FROM employees WHERE id=?", (eid,)).fetchone():
                raise APIError(400, "关联人员不存在")
            dup = conn.execute("SELECT username FROM admins WHERE employee_id=? AND id<>?",
                               (eid, admin_id or 0)).fetchone()
            if dup:
                raise APIError(400, "该人员已关联后台账号「%s」，一人只能关联一个账号" % dup["username"])
        return eid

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
            try:
                tpl = json.loads(role["permissions"] or "{}")
            except Exception:
                tpl = {}
            initial = {k: "none" for k in PERM_KEYS}
            for k, v in tpl.items():
                if k in PERM_KEYS and v in ("view", "edit"):
                    initial[k] = v
            initial.update(self.validate_perms(body.get("direct_permissions", {}), admin))
            self.ensure_within_own(initial, admin)
            eid = self._employee_id(conn, body)
            salt, h = hash_pw(password)
            cur = conn.execute(
                "INSERT INTO admins(username,salt,password_hash,role_id,org_id,employee_id,plain_password,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (username, salt, h, role["id"], org["id"], eid, encrypt_pw(password), now()))
            for k, v in initial.items():
                conn.execute("INSERT INTO admin_permissions(admin_id,menu_key,level) VALUES(?,?,?)",
                             (cur.lastrowid, k, v))
            audit(conn, admin["username"], "新增账号", "admin", username,
                  "组织：" + org["name"] + "；角色：" + role["name"])
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub and sub2 == "permissions":
            uid = int(sub)
            target = self.require_editable_target(conn, admin, uid)
            body = self.read_json()
            direct = {k: "none" for k in PERM_KEYS}
            direct.update(self.validate_perms(body.get("permissions", {}), admin))
            if uid == admin["id"]:
                self.ensure_self_keeps_users(conn, admin, direct_override=direct)
            conn.execute("DELETE FROM admin_permissions WHERE admin_id=?", (uid,))
            for k, v in direct.items():
                conn.execute("INSERT INTO admin_permissions(admin_id,menu_key,level) VALUES(?,?,?)", (uid, k, v))
            audit(conn, admin["username"], "账号授权", "admin", target["username"],
                  ", ".join(f"{PERM_NAMES[k]}:{v}" for k, v in direct.items() if v != "none") or "清空全部菜单权限")
            conn.commit()
            return self.send_json({"ok": True})
        if method == "PUT" and sub:
            uid = int(sub)
            self.require_editable_target(conn, admin, uid)
            row = conn.execute("SELECT * FROM admins WHERE id=?", (uid,)).fetchone()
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
                if uid == admin["id"]:
                    self.ensure_self_keeps_users(conn, admin, role_id=new_role_id)
                conn.execute("UPDATE admins SET org_id=?, role_id=? WHERE id=?", (new_org_id, new_role_id, uid))
            if "employee_id" in body:
                eid = self._employee_id(conn, body, admin_id=uid)
                conn.execute("UPDATE admins SET employee_id=? WHERE id=?", (eid, uid))
                emp = conn.execute("SELECT name FROM employees WHERE id=?", (eid,)).fetchone() if eid else None
                changes.append("关联人员 → " + (emp["name"] if emp else "无"))
            new_pw = str(body.get("password", ""))
            if new_pw:
                if len(new_pw) < 6:
                    raise APIError(400, "密码至少 6 位")
                if hmac.compare_digest(row["password_hash"], hash_pw(new_pw, row["salt"])[1]):
                    raise APIError(400, "新密码不能与原密码相同")
                salt, h = hash_pw(new_pw)
                conn.execute("UPDATE admins SET salt=?, password_hash=?, plain_password=? WHERE id=?",
                             (salt, h, encrypt_pw(new_pw), uid))
                changes.append("重置密码")
            if changes:
                audit(conn, admin["username"], "编辑账号", "admin", row["username"], "；".join(changes))
                conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            uid = int(sub)
            count = conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
            if count <= 1:
                raise APIError(400, "不能删除最后一个管理员")
            if uid == admin["id"]:
                raise APIError(400, "不能删除当前登录账号")
            row = self.require_editable_target(conn, admin, uid)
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

    def mail_config_api(self, conn, method, admin, sub):
        import daily_screen_mail as mail_mod
        if not admin["is_super"]:
            raise APIError(403, "仅超级管理员可配置大屏邮件")
        cfg = mail_mod.load_config()
        if method == "GET" and not sub:
            masked = dict(cfg)
            masked["accounts"] = [
                {"sender": a.get("sender", ""), "auth_code": "********" if a.get("auth_code") else "",
                 "smtp_host": a.get("smtp_host", "smtp.qq.com"), "smtp_port": int(a.get("smtp_port") or 465)}
                for a in cfg.get("accounts", [])]
            return self.send_json({"ok": True, "config": masked})
        if method == "POST" and not sub:
            body = self.read_json()
            old_codes = {a.get("sender"): a.get("auth_code", "") for a in cfg.get("accounts", [])}
            accounts = []
            for a in (body.get("accounts") or []):
                sender = str(a.get("sender") or "").strip()
                code = str(a.get("auth_code") or "").strip()
                if not mail_mod.EMAIL_RE.match(sender):
                    raise APIError(400, "发件邮箱格式不正确：" + sender)
                if not code or code == "********":
                    code = old_codes.get(sender, "")
                if not code:
                    raise APIError(400, "请填写 %s 的 SMTP 授权码" % sender)
                try:
                    port = int(a.get("smtp_port") or 465)
                except Exception:
                    raise APIError(400, "SMTP 端口必须是数字")
                if not 1 <= port <= 65535:
                    raise APIError(400, "SMTP 端口超出范围")
                accounts.append({"sender": sender, "auth_code": code,
                                 "smtp_host": self.clean(a.get("smtp_host") or "smtp.qq.com", 120), "smtp_port": port})
            recips = [str(x).strip() for x in (body.get("recipients") or []) if str(x).strip()]
            for r in recips:
                if not mail_mod.EMAIL_RE.match(r):
                    raise APIError(400, "收件邮箱格式不正确：" + r)
            send_time = str(body.get("send_time") or "22:00").strip()
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", send_time):
                raise APIError(400, "发送时间格式应为 HH:MM，如 22:00")
            cfg["accounts"] = accounts
            cfg["recipients"] = recips
            cfg["send_time"] = send_time
            cfg["enabled"] = bool(body.get("enabled", True))
            mail_mod.save_config(cfg)
            audit(conn, admin["username"], "修改大屏邮件配置", "系统", "",
                  "发件账号 %s 个，收件人 %s 个，每日 %s" % (len(accounts), len(recips), send_time))
            conn.commit()
            return self.send_json({"ok": True})
        if method == "POST" and sub == "test":
            body = self.read_json()
            good = [a for a in cfg["accounts"] if a.get("sender") and a.get("auth_code")]
            if not good:
                raise APIError(400, "请先添加发件邮箱与 SMTP 授权码")
            sender = self.clean(body.get("sender", ""), 191)
            acc = next((a for a in good if a["sender"] == sender), good[0])
            target = self.clean(body.get("recipient", ""), 191)
            recips = [target] if target else cfg["recipients"]
            if not recips:
                raise APIError(400, "请填写收件邮箱")
            mail_mod.queue_test(recipient=target, sender=acc["sender"])
            audit(conn, admin["username"], "测试大屏邮件", "系统", "", "发件 %s → %s" % (acc["sender"], ", ".join(recips)))
            conn.commit()
            return self.send_json({"ok": True, "queued": True, "from": acc["sender"], "to": recips})
        raise APIError(405, "方法不允许")

    def change_password(self, conn, admin):
        body = self.read_json()
        old = str(body.get("old_password", ""))
        new = str(body.get("new_password", ""))
        row = conn.execute("SELECT * FROM admins WHERE id=?", (admin["id"],)).fetchone()
        if not hmac.compare_digest(row["password_hash"], hash_pw(old, row["salt"])[1]):
            raise APIError(400, "原密码不正确，如忘记请联系管理员重置")
        if len(new) < 6:
            raise APIError(400, "新密码至少 6 位")
        if hmac.compare_digest(row["password_hash"], hash_pw(new, row["salt"])[1]):
            raise APIError(400, "新密码不能与原密码相同")
        salt, h = hash_pw(new)
        conn.execute("UPDATE admins SET salt=?, password_hash=?, plain_password=? WHERE id=?",
                     (salt, h, encrypt_pw(new), admin["id"]))
        audit(conn, admin["username"], "修改密码", "admin", admin["id"], "")
        conn.commit()
        return self.send_json({"ok": True})

    def nav_counts(self, conn):
        return {
            "devices": conn.execute("SELECT COUNT(*) FROM devices WHERE deleted_at IS NULL").fetchone()[0],
            "sims": conn.execute("SELECT COUNT(*) FROM sims WHERE deleted_at IS NULL").fetchone()[0],
            "wechats": conn.execute("SELECT COUNT(*) FROM wechats WHERE deleted_at IS NULL").fetchone()[0],
        }

    # ---------- 目标大屏 ----------
    def screen_list_rows(self, conn, root):
        cfg = SCREEN_LIST_CONFIG[root]
        cols = ", ".join(f[0] for f in cfg["fields"])
        return [dict(id=r["id"], sort_order=r["sort_order"],
                     **{f[0]: r[f[0]] for f in cfg["fields"]})
                for r in conn.execute("SELECT id, sort_order, %s FROM %s ORDER BY sort_order, id" % (cols, cfg["table"])).fetchall()]

    def screen_list_title(self, conn, root):
        cfg = SCREEN_LIST_CONFIG[root]
        row = conn.execute("SELECT v FROM sys_meta WHERE k=?", (cfg["title_key"],)).fetchone()
        return (row["v"] if row and row["v"] else cfg["default_title"])

    def screen_data(self, conn, admin):
        today = datetime.now().strftime("%Y-%m-%d")
        accounts = {r["employee_id"]: r["username"] for r in conn.execute(
            "SELECT employee_id, username FROM admins WHERE employee_id IS NOT NULL")}
        scores = {r[0]: r[1] for r in conn.execute(
            """SELECT a.employee_id, COUNT(*) FROM reports r
               JOIN admins a ON a.username=r.username
               WHERE r.deleted_at IS NULL AND r.review_status='approved'
                 AND SUBSTR(r.reviewed_at,1,10)=?
               GROUP BY a.employee_id""", (today,))}
        targets = {r[0]: r[1] for r in conn.execute(
            "SELECT dept_id, target_count FROM group_daily_targets WHERE target_date=?", (today,))}
        my_emp = conn.execute("SELECT dept_id, role_in_dept FROM employees WHERE id=?",
                              (admin.get("employee_id"),)).fetchone() if admin.get("employee_id") else None
        groups = []
        for d in conn.execute(
                "SELECT id, name FROM departments WHERE level='小组' AND status='启用' ORDER BY sort_order, id").fetchall():
            did = d["id"]
            emps = conn.execute(
                "SELECT id, name, role_in_dept FROM employees WHERE dept_id=? AND status='在职' ORDER BY id",
                (did,)).fetchall()
            leader = next((e for e in emps if e["role_in_dept"] == "组长"), None)
            members = [{"employee_id": e["id"], "name": e["name"],
                        "role_in_dept": e["role_in_dept"] or "组员",
                        "username": accounts.get(e["id"], ""),
                        "completed": scores.get(e["id"], 0)} for e in emps]
            is_leader = bool(my_emp and my_emp["dept_id"] == did and my_emp["role_in_dept"] == "组长")
            groups.append({
                "dept_id": did, "name": d["name"],
                "leader_name": leader["name"] if leader else "",
                "leader_username": accounts.get(leader["id"], "") if leader else "",
                "target": targets.get(did, 0), "target_set": did in targets,
                "completed": sum(m["completed"] for m in members),
                "members": members,
                "can_edit_target": bool(admin["is_super"] or is_leader),
            })
        total_target = sum(g["target"] for g in groups)
        total_completed = sum(g["completed"] for g in groups)
        return {"ok": True, "date": today, "groups": groups,
                "total_target": total_target, "total_completed": total_completed,
                "rate": round(total_completed / total_target * 100, 1) if total_target else 0,
                "sign_title": self.screen_list_title(conn, "screen-signs"),
                "visit_title": self.screen_list_title(conn, "screen-visits"),
                "sign_orders": self.screen_list_rows(conn, "screen-signs"),
                "visits": self.screen_list_rows(conn, "screen-visits"),
                "user": {"username": admin["username"], "name": admin.get("employee_name", ""),
                         "is_super": admin["is_super"]}}

    def set_screen_target(self, conn, admin):
        body = self.read_json()
        try:
            did = int(body.get("dept_id") or 0)
            target = int(body.get("target_count") or 0)
        except (TypeError, ValueError):
            raise APIError(400, "参数不合法")
        if not did or target < 0 or target > 1000000:
            raise APIError(400, "目标数需为 0 ~ 1000000 的整数")
        dept = conn.execute("SELECT id, name, level FROM departments WHERE id=?", (did,)).fetchone()
        if not dept or dept["level"] != "小组":
            raise APIError(400, "只能设置小组的今日目标")
        if not admin["is_super"]:
            emp = conn.execute("SELECT dept_id, role_in_dept FROM employees WHERE id=?",
                               (admin.get("employee_id"),)).fetchone() if admin.get("employee_id") else None
            if not emp or emp["dept_id"] != did or emp["role_in_dept"] != "组长":
                raise APIError(403, "只有本组组长或超级管理员可以设置今日目标")
        today = datetime.now().strftime("%Y-%m-%d")
        who = admin.get("employee_name") or admin["username"]
        conn.execute(
            """REPLACE INTO group_daily_targets(dept_id,target_date,target_count,set_by,set_by_name,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?)""",
            (did, today, target, admin["username"], who, now(), now()))
        audit(conn, admin["username"], "设置今日目标", "目标大屏", did,
              "%s · 目标 %s" % (dept["name"], target))
        conn.commit()
        return self.send_json({"ok": True})

    def screen_list_api(self, conn, method, admin, root, sub):
        cfg = SCREEN_LIST_CONFIG[root]
        tbl, label = cfg["table"], cfg["label"]
        fields = cfg["fields"]

        def row_values(body):
            vals = {}
            for key, _, lim in fields:
                vals[key] = self.clean(body.get(key, ""), lim)
            try:
                vals["sort_order"] = int(body.get("sort_order") or 0)
            except (TypeError, ValueError):
                vals["sort_order"] = 0
            return vals

        if method == "GET" and not sub:
            return self.send_json({"ok": True, "rows": self.screen_list_rows(conn, root),
                                   "title": self.screen_list_title(conn, root),
                                   "fields": [{"key": k, "label": lb} for k, lb, _ in fields]})
        if method == "POST" and not sub:
            body = self.read_json()
            vals = row_values(body)
            if not vals[fields[0][0]]:
                raise APIError(400, "请填写%s" % fields[0][1])
            cols = ", ".join(list(vals.keys()) + ["created_at", "updated_at"])
            marks = ", ".join(["?"] * (len(vals) + 2))
            t = now()
            conn.execute("INSERT INTO %s(%s) VALUES(%s)" % (tbl, cols, marks),
                         tuple(vals.values()) + (t, t))
            audit(conn, admin["username"], "新增" + label, "目标大屏", "",
                  " · ".join("%s:%s" % (lb, vals[k]) for k, lb, _ in fields))
            conn.commit()
            return self.send_json({"ok": True})
        if method == "POST" and sub in ("title", "bulk"):
            body = self.read_json()
            if sub == "title":
                title = self.clean(body.get("title", ""), 100)
                if not title:
                    raise APIError(400, "标题不能为空")
                conn.execute("REPLACE INTO sys_meta(k,v) VALUES(?,?)", (cfg["title_key"], title))
                audit(conn, admin["username"], "修改大屏标题", "目标大屏", "", title)
                conn.commit()
                return self.send_json({"ok": True, "title": title})
            text = str(body.get("text") or "")
            rows = []
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                parts = [p.strip() for p in re.split(r"\t|[,，]| {2,}", line)]
                if parts and parts[0] in ("序号", "客户", "编号"):
                    continue
                vals = (parts + [""] * len(fields))[:len(fields)]
                if not vals[0]:
                    continue
                rows.append([self.clean(v, lim) for v, (_, _, lim) in zip(vals, fields)])
            if not rows:
                raise APIError(400, "没有解析到有效数据，请按每行「客户, 金额/时间, 签单人/接待人」粘贴")
            t = now()
            conn.execute("DELETE FROM %s" % tbl)
            for i, vals in enumerate(rows):
                cols = ", ".join(f[0] for f in fields) + ", sort_order, created_at, updated_at"
                marks = ", ".join(["?"] * (len(fields) + 3))
                conn.execute("INSERT INTO %s(%s) VALUES(%s)" % (tbl, cols, marks),
                             tuple(vals) + (i, t, t))
            audit(conn, admin["username"], "批量覆盖" + label, "目标大屏", "", "共 %d 条" % len(rows))
            conn.commit()
            return self.send_json({"ok": True, "count": len(rows)})
        if sub and re.fullmatch(r"\d+", sub):
            rid = int(sub)
            if not conn.execute("SELECT 1 FROM %s WHERE id=?" % tbl, (rid,)).fetchone():
                raise APIError(404, "记录不存在")
            if method == "POST":
                vals = row_values(self.read_json())
                if not vals[fields[0][0]]:
                    raise APIError(400, "请填写%s" % fields[0][1])
                sets = ", ".join("%s=?" % k for k in vals) + ", updated_at=?"
                conn.execute("UPDATE %s SET %s WHERE id=?" % (tbl, sets),
                             tuple(vals.values()) + (now(), rid))
                audit(conn, admin["username"], "编辑" + label, "目标大屏", rid,
                      " · ".join("%s:%s" % (lb, vals[k]) for k, lb, _ in fields))
                conn.commit()
                return self.send_json({"ok": True})
            if method == "DELETE":
                conn.execute("DELETE FROM %s WHERE id=?" % tbl, (rid,))
                audit(conn, admin["username"], "删除" + label, "目标大屏", rid, "")
                conn.commit()
                return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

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
            where, params = ["deleted_at IS NULL"], []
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
            clause = " WHERE " + " AND ".join(where)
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
            old = conn.execute(f"SELECT * FROM {table} WHERE id=? AND deleted_at IS NULL", (rid,)).fetchone()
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
            row = conn.execute(f"SELECT * FROM {table} WHERE id=? AND deleted_at IS NULL", (rid,)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            self.soft_delete(conn, admin, table, rid, label, f"{order_col}={row[order_col]}")
            return self.send_json({"ok": True})

        raise APIError(405, "方法不允许")

    def quick_status(self, conn, admin, root, table, label, rid):
        body = self.read_json()
        row = conn.execute(f"SELECT * FROM {table} WHERE id=? AND deleted_at IS NULL", (rid,)).fetchone()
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
        conn.execute(f"UPDATE {table} SET {field}=?, updated_at=? WHERE id IN ({marks}) AND deleted_at IS NULL",
                     [value, now()] + ids)
        audit(conn, admin["username"], "批量修改状态", label, f"{len(ids)}条", f"{field} → {value or '空'}")
        conn.commit()
        return self.send_json({"ok": True, "count": len(ids)})

    def cancelled_api(self, conn, method, admin, sub, q):
        if method == "GET":
            kw = self.clean(q.get("q", ""), 100)
            if kw:
                rows = conn.execute(
                    "SELECT * FROM cancelled WHERE deleted_at IS NULL AND (phone LIKE ? OR remark LIKE ?) ORDER BY id DESC",
                    ("%" + kw + "%", "%" + kw + "%")).fetchall()
            else:
                rows = conn.execute("SELECT * FROM cancelled WHERE deleted_at IS NULL ORDER BY id DESC").fetchall()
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
            row = conn.execute("SELECT * FROM cancelled WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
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
            row = conn.execute("SELECT * FROM cancelled WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            self.soft_delete(conn, admin, "cancelled", int(sub), "注销卡", row["phone"])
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
        sql = "SELECT files FROM reports WHERE deleted_at IS NULL" if admin["is_super"] \
            else "SELECT files FROM reports WHERE deleted_at IS NULL AND username=?"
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
                "SELECT * FROM reports WHERE deleted_at IS NULL AND username=? ORDER BY id DESC",
                (admin["username"],)).fetchall()]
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
            vals = {k: self.clean(str(body.get(k) or ""), lim) for k, lim in REPORT_LEAD_LIMITS.items()}
            t = now()
            cols = ["remark", "files", "username"] + list(REPORT_LEAD_LIMITS) + ["created_at", "updated_at"]
            args = [remark, json.dumps(files, ensure_ascii=False), admin["username"]] + \
                   list(vals.values()) + [t, t]
            cur = conn.execute(
                "INSERT INTO reports(%s) VALUES(%s)" % (",".join(cols), ",".join(["?"] * len(cols))), args)
            audit(conn, admin["username"], "新增", "客资上报", cur.lastrowid,
                  f"{len(files)}张图片" + (" · " + (vals["contact"] or remark) if (vals["contact"] or remark) else ""))
            notify_super_admins(
                conn, ntype="report_submitted",
                title=f"{admin['username']} 提交了客资上报",
                content=vals["contact"] or remark[:120] or f"{len(files)} 张凭证图片", report_id=cur.lastrowid)
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub:
            row = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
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
            vals = {k: self.clean(str(body.get(k, row[k] or "")), lim) for k, lim in REPORT_LEAD_LIMITS.items()}
            sets = ["remark=?", "files=?"] + [k + "=?" for k in REPORT_LEAD_LIMITS] + ["updated_at=?"]
            args = [remark, json.dumps(files, ensure_ascii=False)] + list(vals.values()) + [now(), int(sub)]
            conn.execute("UPDATE reports SET %s WHERE id=?" % ",".join(sets), args)
            audit(conn, admin["username"], "编辑", "客资上报", sub, remark or vals["contact"] or "更新凭证")
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            row = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            if row["username"] != admin["username"]:
                raise APIError(403, "只能删除自己上报的记录")
            try:
                files = json.loads(row["files"] or "[]")
            except Exception:
                files = []
            self.soft_delete(conn, admin, "reports", int(sub), "客资上报",
                             row["remark"] or f"{len(files)}张图片")
            self.unlink_lead_from_review(conn, admin, int(sub))
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def uploader_display_name(self, conn, username):
        """上报账号优先取关联人员姓名，未关联人员时用账号名。"""
        row = conn.execute(
            "SELECT e.name FROM admins a LEFT JOIN employees e ON e.id=a.employee_id WHERE a.username=?",
            (username,)).fetchone()
        return (row["name"] if row and row["name"] else username) or ""

    def sync_lead_from_review(self, conn, admin, rid, lead_data, uploaded_at="", assigned_to="", uploader_name=""):
        """审核通过时同步客资字段到 leads：日期取上报时间，截流人取上传人，对接人取分派人。"""
        fields = {k: self.clean(str(lead_data.get(k) or ""), lim)
                  for k, lim in LEAD_FIELD_LIMITS.items()}
        if uploader_name:
            fields["interceptor"] = self.clean(uploader_name, LEAD_FIELD_LIMITS["interceptor"])
        if assigned_to:
            fields["dock_person"] = self.clean(assigned_to, LEAD_FIELD_LIMITS["dock_person"])
        upload_date = str(uploaded_at or "")[:10]
        fields["lead_date"] = upload_date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", upload_date) \
            else datetime.now().strftime("%Y-%m-%d")
        t = now()
        existing = conn.execute("SELECT id FROM leads WHERE source_report_id=?", (rid,)).fetchone()
        if existing:
            conn.execute(
                "UPDATE leads SET %s, deleted_at=NULL, deleted_by='', updated_at=? WHERE id=?" %
                ",".join(k + "=?" for k in LEAD_FIELD_LIMITS),
                tuple(fields[k] for k in LEAD_FIELD_LIMITS) + (t, existing["id"]))
            lid = existing["id"]
        else:
            cols = list(LEAD_FIELD_LIMITS) + ["created_by", "source_report_id", "created_at", "updated_at"]
            vals = tuple(fields[k] for k in LEAD_FIELD_LIMITS) + (admin["username"], rid, t, t)
            lid = conn.execute(
                "INSERT INTO leads(%s) VALUES(%s)" % (",".join(cols), ",".join(["?"] * len(cols))),
                vals).lastrowid
        audit(conn, admin["username"], "同步客资信息", "客资信息", lid, "审核报告 #%s" % rid)
        return lid

    def unlink_lead_from_review(self, conn, admin, rid):
        row = conn.execute(
            "SELECT id FROM leads WHERE source_report_id=? AND deleted_at IS NULL", (rid,)).fetchone()
        if row:
            conn.execute("UPDATE leads SET deleted_at=?, deleted_by=? WHERE id=?",
                         (now(), admin["username"], row["id"]))
            audit(conn, admin["username"], "删除", "客资信息", row["id"], "审核驳回联动 · 报告 #%s" % rid)

    def review_api(self, conn, method, admin, sub, sub2, q):
        if method == "GET" and not sub:
            status = self.clean(q.get("status", ""), 20)
            if status in ("pending", "approved", "rejected"):
                rows = conn.execute(
                    "SELECT * FROM reports WHERE deleted_at IS NULL AND review_status=? ORDER BY id DESC",
                    (status,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM reports WHERE deleted_at IS NULL ORDER BY id DESC").fetchall()
            out = []
            for row in rows:
                r = dict(row)
                try:
                    r["files"] = json.loads(r["files"] or "[]")
                except Exception:
                    r["files"] = []
                out.append(r)
            return self.send_json({"ok": True, "rows": out, "total": len(out)})
        if method == "GET" and sub and sub2 == "parse":
            row = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            fields = extract_lead_fields(row["remark"])
            for k in REPORT_LEAD_LIMITS:
                if row[k]:
                    fields[k] = row[k]
            fields.pop("lead_date", None)
            fields.pop("dock_person", None)
            linked = conn.execute(
                "SELECT id, contact, uid FROM leads WHERE source_report_id=? AND deleted_at IS NULL",
                (int(sub),)).fetchone()
            dup_count = 0
            vals = [fields["contact"], fields["uid"]]
            if any(vals):
                where = ["deleted_at IS NULL", "(source_report_id IS NULL OR source_report_id<>?)"]
                args = [int(sub)]
                conds = []
                for v in vals:
                    if v:
                        conds.append("contact=?")
                        conds.append("uid=?")
                        args += [v, v]
                if conds:
                    dup_count = conn.execute(
                        "SELECT COUNT(*) FROM leads WHERE " + " AND ".join(where) +
                        " AND (" + " OR ".join(conds) + ")", args).fetchone()[0]
            return self.send_json({"ok": True, "fields": fields,
                                   "linked": dict(linked) if linked else None, "dup_count": dup_count})
        if method == "POST" and sub and sub2 != "assign":
            row = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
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
            if status == "approved" and isinstance(body.get("lead"), dict):
                self.sync_lead_from_review(conn, admin, int(sub), body["lead"], row["created_at"],
                                           row["assigned_to"], self.uploader_display_name(conn, row["username"]))
            elif status == "rejected":
                self.unlink_lead_from_review(conn, admin, int(sub))
            notify(conn, row["username"], "review_" + status,
                   "客资上报已" + label,
                   ("审核意见：" + note if note else "审核人：" + admin["username"]),
                   int(sub))
            conn.commit()
            return self.send_json({"ok": True})
        if method == "POST" and sub and sub2 == "assign":
            row = conn.execute("SELECT * FROM reports WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            body = self.read_json()
            assigned_to = self.clean(body.get("assigned_to", ""), 191)
            conn.execute(
                "UPDATE reports SET assigned_to=?, assigned_by=?, assigned_at=?, updated_at=? WHERE id=?",
                (assigned_to, admin["username"] if assigned_to else "", now() if assigned_to else "", now(), int(sub)))
            audit(conn, admin["username"], "分派客资", "客资列表", sub,
                  "分派给 " + assigned_to if assigned_to else "取消分派")
            lead = conn.execute(
                "SELECT id, dock_person FROM leads WHERE source_report_id=? AND deleted_at IS NULL",
                (int(sub),)).fetchone()
            if lead:
                if assigned_to:
                    conn.execute("UPDATE leads SET dock_person=?, updated_at=? WHERE id=?",
                                 (assigned_to, now(), lead["id"]))
                    audit(conn, admin["username"], "同步对接人", "客资信息", lead["id"],
                          "分派给 " + assigned_to + " · 报告 #%s" % sub)
                elif row["assigned_to"] and lead["dock_person"] == row["assigned_to"]:
                    conn.execute("UPDATE leads SET dock_person='', updated_at=? WHERE id=?",
                                 (now(), lead["id"]))
                    audit(conn, admin["username"], "同步对接人", "客资信息", lead["id"],
                          "取消分派 · 报告 #%s" % sub)
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    LEAD_FIELDS = ("lead_date", "contact", "source", "uid", "interceptor", "gender",
                   "ip_region", "situation", "dock_person", "status", "remark")

    def leads_api(self, conn, method, admin, sub, q):
        if method == "GET" and not sub:
            where, params = ["deleted_at IS NULL"], []
            kw = self.clean(q.get("q", ""), 100)
            if kw:
                where.append("(contact LIKE ? OR uid LIKE ? OR situation LIKE ? OR interceptor LIKE ? OR dock_person LIKE ? OR remark LIKE ?)")
                params += ["%" + kw + "%"] * 6
            for field in ("month", "source", "interceptor", "dock_person", "status", "gender"):
                val = self.clean(q.get(field, ""), 100)
                if val:
                    if field == "month":
                        where.append("lead_date LIKE ?")
                        params.append(val + "%")
                    else:
                        where.append(field + "=?")
                        params.append(val)
            cond = " WHERE " + " AND ".join(where)
            total = conn.execute("SELECT COUNT(*) FROM leads" + cond, params).fetchone()[0]
            page = max(1, int(q.get("page", 1) or 1))
            size = min(200, max(1, int(q.get("size", 20) or 20)))
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM leads" + cond + " ORDER BY lead_date DESC, id DESC LIMIT ? OFFSET ?",
                params + [size, (page - 1) * size]).fetchall()]
            opts = {}
            for field in ("source", "interceptor", "dock_person", "status", "gender"):
                opts[field] = [r[0] for r in conn.execute(
                    f"SELECT DISTINCT {field} FROM leads WHERE deleted_at IS NULL AND TRIM({field})<>'' ORDER BY {field}").fetchall()]
            months = [r[0] for r in conn.execute(
                "SELECT DISTINCT SUBSTR(lead_date,1,7) FROM leads WHERE deleted_at IS NULL AND LENGTH(lead_date)>=7 ORDER BY 1 DESC").fetchall()]
            return self.send_json({"ok": True, "rows": rows, "total": total, "options": opts, "months": months})
        if method == "POST" and not sub:
            body = self.read_json()
            vals = {f: self.clean(body.get(f, ""), 2000 if f == "situation" else 200) for f in self.LEAD_FIELDS}
            if not vals["contact"] and not vals["uid"]:
                raise APIError(400, "联系方式和 uid 至少填写一项")
            t = now()
            cur = conn.execute(
                "INSERT INTO leads(%s, created_by, created_at, updated_at) VALUES(%s)" %
                (",".join(self.LEAD_FIELDS), ",".join(["?"] * (len(self.LEAD_FIELDS) + 3))),
                [vals[f] for f in self.LEAD_FIELDS] + [admin["username"], t, t])
            audit(conn, admin["username"], "新增客资", "客资信息", cur.lastrowid, vals["contact"] or vals["uid"])
            conn.commit()
            return self.send_json({"ok": True, "id": cur.lastrowid})
        if method == "PUT" and sub:
            row = conn.execute("SELECT * FROM leads WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            body = self.read_json()
            vals = {f: self.clean(body.get(f, row[f]), 2000 if f == "situation" else 200) for f in self.LEAD_FIELDS}
            if not vals["contact"] and not vals["uid"]:
                raise APIError(400, "联系方式和 uid 至少填写一项")
            conn.execute("UPDATE leads SET %s, updated_at=? WHERE id=?" % ",".join(f + "=?" for f in self.LEAD_FIELDS),
                         [vals[f] for f in self.LEAD_FIELDS] + [now(), int(sub)])
            audit(conn, admin["username"], "编辑客资", "客资信息", sub, vals["contact"] or vals["uid"])
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub:
            row = conn.execute("SELECT * FROM leads WHERE id=? AND deleted_at IS NULL", (int(sub),)).fetchone()
            if not row:
                raise APIError(404, "记录不存在")
            self.soft_delete(conn, admin, "leads", int(sub), "客资信息", row["contact"] or row["uid"])
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    def lookup_api(self, conn, admin, q):
        uid = self.clean(q.get("uid", ""), 200)
        contact = self.clean(q.get("contact", ""), 200)
        if uid:
            field, kw = "uid", uid
        elif contact:
            field, kw = "contact", contact
        else:
            raise APIError(400, "请输入 uid 或联系方式")
        rows = conn.execute(
            "SELECT 1 FROM leads WHERE deleted_at IS NULL AND %s=? LIMIT 50" % field,
            (kw,)).fetchall()
        audit(conn, admin["username"], "查询客资", "客资查询", "", f"{field}: {kw} → {len(rows)}条")
        conn.commit()
        return self.send_json({"ok": True, "field": field, "keyword": kw,
                               "exists": bool(rows), "count": len(rows)})

    # ---------- 铃铛消息通知 ----------
    def notifications_api(self, conn, method, admin, sub, q):
        user = admin["username"]
        if method == "GET" and not sub:
            try:
                limit = max(1, min(int(q.get("limit", 20)), 100))
                before = int(q.get("before") or 0)
            except (TypeError, ValueError):
                raise APIError(400, "参数不合法")
            sql = ("SELECT id, ntype, title, content, report_id, is_read, created_at FROM notifications "
                   "WHERE recipient=?")
            args = [user]
            if before > 0:
                sql += " AND id<?"
                args.append(before)
            rows = [dict(r) for r in conn.execute(sql + " ORDER BY id DESC LIMIT ?", args + [limit]).fetchall()]
            cursor = rows[-1]["id"] if rows else (before if before > 0 else 0)
            has_more = conn.execute(
                "SELECT 1 FROM notifications WHERE recipient=? AND id<? LIMIT 1", (user, cursor)).fetchone() is not None
            total = conn.execute(
                "SELECT COUNT(*) FROM notifications WHERE recipient=?", (user,)).fetchone()[0]
            unread = conn.execute(
                "SELECT COUNT(*) FROM notifications WHERE recipient=? AND is_read=0", (user,)).fetchone()[0]
            return self.send_json({"ok": True, "rows": rows, "unread": unread,
                                   "total": total, "has_more": has_more})
        if method == "POST" and sub == "read":
            body = self.read_json()
            nid = int(body.get("id") or 0)
            if not nid:
                raise APIError(400, "参数不合法")
            conn.execute("UPDATE notifications SET is_read=1 WHERE id=? AND recipient=?", (nid, user))
            conn.commit()
            return self.send_json({"ok": True})
        if method == "POST" and sub == "read-all":
            conn.execute("UPDATE notifications SET is_read=1 WHERE recipient=?", (user,))
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub == "clear-read":
            cur = conn.execute("DELETE FROM notifications WHERE recipient=? AND is_read=1", (user,))
            conn.commit()
            return self.send_json({"ok": True, "deleted": cur.rowcount})
        if method == "DELETE" and sub:
            try:
                nid = int(sub)
            except ValueError:
                raise APIError(400, "参数不合法")
            cur = conn.execute("DELETE FROM notifications WHERE id=? AND recipient=?", (nid, user))
            if not cur.rowcount:
                raise APIError(404, "消息不存在或已删除")
            conn.commit()
            return self.send_json({"ok": True})
        raise APIError(405, "方法不允许")

    # ---------- 回收站（仅超管） ----------
    def trash_api(self, conn, method, admin, sub, sub2, q):
        if not admin["is_super"]:
            raise APIError(403, "仅超级管理员可使用回收站")
        if method == "GET" and not sub:
            table = self.clean(q.get("table", ""), 32)
            if table and table not in TRASH_TABLES:
                raise APIError(400, "不支持的台账类型")
            kw = self.clean(q.get("q", ""), 100)
            counts = {t: conn.execute("SELECT COUNT(*) FROM %s WHERE deleted_at IS NOT NULL" % t).fetchone()[0]
                      for t in TRASH_TABLES}
            items = []
            for t, (label, title_col) in TRASH_TABLES.items():
                if table and t != table:
                    continue
                where = ["deleted_at IS NOT NULL"]
                params = []
                if kw:
                    where.append("(%s LIKE ? OR CAST(id AS CHAR) LIKE ? OR deleted_by LIKE ?)" % title_col)
                    params += ["%" + kw + "%"] * 3
                rows = conn.execute(
                    "SELECT * FROM %s WHERE %s ORDER BY deleted_at DESC, id DESC LIMIT 1000" %
                    (t, " AND ".join(where)), params).fetchall()
                for r in rows:
                    d = dict(r)
                    title = str(d.get(title_col) or "").strip()
                    if t == "reports":
                        try:
                            n = len(json.loads(d.get("files") or "[]"))
                        except Exception:
                            n = 0
                        title = title or ("%d 张凭证图片" % n)
                        extra = "上报人：" + (d.get("username") or "")
                    elif t == "leads":
                        extra = " · ".join(str(x) for x in (d.get("uid"), d.get("contact"), d.get("lead_date")) if x)
                    elif t == "devices":
                        extra = " · ".join(str(x) for x in (d.get("operator"), d.get("slot1_number"), d.get("slot2_number")) if x)
                    elif t == "sims":
                        extra = " · ".join(str(x) for x in (d.get("name"), d.get("phone"), d.get("carrier")) if x)
                    elif t == "wechats":
                        extra = " · ".join(str(x) for x in (d.get("operator"), d.get("nickname"), d.get("wechat_id")) if x)
                    elif t == "notes":
                        extra = str(d.get("content") or "")[:80]
                    else:
                        extra = str(d.get("remark") or "")[:80]
                    items.append({"table": t, "table_label": label, "id": d["id"],
                                  "title": title or ("#%s" % d["id"]), "extra": extra,
                                  "deleted_at": d.get("deleted_at") or "",
                                  "deleted_by": d.get("deleted_by") or "",
                                  "created_at": d.get("created_at") or ""})
            items.sort(key=lambda x: (x["deleted_at"], x["id"]), reverse=True)
            total = len(items)
            page = max(1, int(q.get("page", 1) or 1))
            size = min(200, max(1, int(q.get("size", 20) or 20)))
            return self.send_json({"ok": True, "rows": items[(page - 1) * size:page * size],
                                   "total": total, "page": page, "size": size,
                                   "counts": counts, "tables": {k: v[0] for k, v in TRASH_TABLES.items()}})
        if method == "POST" and sub == "restore":
            body = self.read_json()
            table = self.clean(body.get("table", ""), 32)
            rid = int(body.get("id") or 0)
            if table not in TRASH_TABLES or not rid:
                raise APIError(400, "参数不合法")
            cur = conn.execute(
                "UPDATE %s SET deleted_at=NULL, deleted_by='' WHERE id=? AND deleted_at IS NOT NULL" % table,
                (rid,))
            if not cur.rowcount:
                raise APIError(404, "回收站中不存在该记录")
            audit(conn, admin["username"], "恢复", TRASH_TABLES[table][0], rid, "")
            conn.commit()
            return self.send_json({"ok": True})
        if method == "DELETE" and sub and sub2:
            table = sub
            if table not in TRASH_TABLES or not str(sub2).isdigit():
                raise APIError(400, "参数不合法")
            rid = int(sub2)
            row = conn.execute("SELECT * FROM %s WHERE id=? AND deleted_at IS NOT NULL" % table, (rid,)).fetchone()
            if not row:
                raise APIError(404, "回收站中不存在该记录")
            files = []
            if table == "reports":
                try:
                    files = json.loads(row["files"] or "[]")
                except Exception:
                    files = []
            conn.execute("DELETE FROM %s WHERE id=? AND deleted_at IS NOT NULL" % table, (rid,))
            audit(conn, admin["username"], "彻底删除", TRASH_TABLES[table][0], rid, "")
            conn.commit()
            if table == "reports":
                for f in files:
                    name = self._safe_upload_name(f)
                    ref = conn.execute(
                        "SELECT 1 FROM reports WHERE deleted_at IS NULL AND files LIKE ? LIMIT 1",
                        ("%" + name + "%",)).fetchone()
                    if not ref:
                        try:
                            (UPLOAD_DIR / name).unlink(missing_ok=True)
                        except Exception:
                            pass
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

        devs = conn.execute("SELECT * FROM devices WHERE deleted_at IS NULL ORDER BY id").fetchall()
        make_sheet("账号清单 ", "网络部设备信息登记 Network Department Equipment Information Registration",
                   ["设备编号", "运营人", "卡槽1", "运营商", "抖音uid", "绑定号码", "账号状态",
                    "卡槽2", "运营商", "抖音uid", "绑定号码", "账号状态"],
                   [[d[f] for f in DEVICE_FIELDS] for d in devs], 4, True)
        sims = conn.execute("SELECT * FROM sims WHERE deleted_at IS NULL ORDER BY id").fetchall()
        make_sheet("手机卡", "手机卡信息登记 Mobile SIM card information registration",
                   ["编号", "姓名", "手机号码", "主副卡", "使用情况", "抖音状态", "绑定APP", "备注", "运营商"],
                   [[s[f] for f in SIM_FIELDS] for s in sims], 6, True)
        wxs = conn.execute("SELECT * FROM wechats WHERE deleted_at IS NULL ORDER BY id").fetchall()
        make_sheet("微信号", "网络部微信登记 Network Department WeChat Sign-up",
                   ["运营人", "微信名称", "微信号", "密码", "绑定号码", "实名"],
                   [[w[f] for f in WECHAT_FIELDS] for w in wxs], 6, True)
        notes = conn.execute("SELECT * FROM notes WHERE deleted_at IS NULL ORDER BY id").fetchall()
        ws = wb.create_sheet("备注")
        for r, n in enumerate(notes, 2):
            ws.cell(r, 2, n["note_date"])
            ws.cell(r, 3, n["content"])
        ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 14, 70
        ws = wb.create_sheet("注销卡")
        ws.cell(1, 3, "注销号码")
        ws.cell(1, 4, "备注")
        for r, c in enumerate(conn.execute("SELECT phone, remark FROM cancelled WHERE deleted_at IS NULL ORDER BY id").fetchall(), 2):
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
        ws.cell(1, 10, "分派给")
        status_label = {"pending": "待审核", "approved": "已通过", "rejected": "已驳回"}
        sql = "SELECT * FROM reports WHERE deleted_at IS NULL ORDER BY id" if admin["is_super"] else \
              "SELECT * FROM reports WHERE deleted_at IS NULL AND username=? ORDER BY id"
        params = () if admin["is_super"] else (admin["username"],)
        for r, p in enumerate(conn.execute(sql, params).fetchall(), 2):
            ws.cell(r, 3, p["username"])
            ws.cell(r, 4, p["remark"])
            ws.cell(r, 5, "、".join(json.loads(p["files"] or "[]")))
            ws.cell(r, 6, p["created_at"])
            ws.cell(r, 7, status_label.get(p["review_status"], p["review_status"]))
            ws.cell(r, 8, p["review_note"])
            ws.cell(r, 9, p["reviewed_by"])
            ws.cell(r, 10, p["assigned_to"])
        if admin["is_super"]:
            ws = wb.create_sheet("客资信息")
            heads = ["日期", "联系方式", "客户来源", "uid", "截流人", "性别", "ip(地区)",
                     "客户情况", "对接人", "备注", "录入人", "录入时间"]
            for i, h in enumerate(heads, 3):
                ws.cell(1, i, h)
            lead_cols = ("lead_date", "contact", "source", "uid", "interceptor", "gender",
                         "ip_region", "situation", "dock_person", "remark", "created_by", "created_at")
            for r, ld in enumerate(conn.execute("SELECT * FROM leads WHERE deleted_at IS NULL ORDER BY lead_date DESC, id DESC").fetchall(), 2):
                for i, c in enumerate(lead_cols, 3):
                    ws.cell(r, i, ld[c])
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
