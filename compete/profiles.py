"""浏览器和小程序共用的独立会话、加密健康档案及报告草稿。"""
import hashlib
import json
import secrets
import sqlite3
import threading
import time
import unicodedata
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import Blueprint, current_app, g, jsonify, request
from werkzeug.local import LocalProxy

from measurements import report_drafts, validate_record
from medical_terms import CATALOG


profiles = Blueprint("profiles", __name__)
COOKIE = "health_session"
LIFETIME = 3600
MAX_RECORDS = 2000
_lock = threading.RLock()
_clients = {}
_failures = defaultdict(deque)


@dataclass
class Client:
    account: bytes = b""
    key: bytes = b""
    view: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    touched: float = field(default_factory=time.monotonic)
    sessions: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    plans: dict = field(default_factory=dict)
    consultations: dict = field(default_factory=dict)
    revision: int = 0
    dialogs: dict = field(default_factory=dict)
    progress: dict = field(default_factory=dict)
    connection: object = field(default=None, repr=False)
    turning: object = field(default_factory=threading.Lock)


def invalidate_consultations(uid):
    """同一档案的任一设备修改资料后，旧咨询不能继续使用之前的内容。"""
    with _lock:
        for client in _clients.values():
            if client.account == uid:
                client.revision += 1
                client.consultations.clear()


sessions = LocalProxy(lambda: g.client.sessions)
session_meta = LocalProxy(lambda: g.client.meta)
medication_plans = LocalProxy(lambda: g.client.plans)


def _rotate(client):
    with _lock:
        _clients.pop(getattr(g, "token", ""), None)
        g.token = secrets.token_urlsafe(32)
        g.client = _clients[g.token] = client
        g.rotated = True


@profiles.before_app_request
def identify():
    if request.path.startswith("/static/"):
        return
    g.mobile = request.headers.get("X-Health-Client") == "mini"
    # 小程序只使用显式会话头，不读取浏览器 Cookie。
    if not g.mobile and request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("Origin")
        if origin and (urlsplit(origin).netloc != request.host or urlsplit(origin).scheme != request.scheme):
            return jsonify(success=False, error="请从服务本身打开页面"), 403
    g.token = (request.headers.get("X-Health-Session") if g.mobile else request.cookies.get(COOKIE)) or ""
    # 这是随会话轮换的页面标识，不能替代 Cookie。旧标签页不能使用新档案的权限。
    view = request.headers.get("X-Health-View")
    if request.path == "/api/records/draft" and not request.is_json:
        view = request.form.get("view", view)
    now = time.monotonic()
    with _lock:
        for key in [k for k, c in _clients.items() if now - c.touched > LIFETIME]:
            _clients.pop(key, None)
        if view is not None and (g.token not in _clients or view != _clients[g.token].view):
            return jsonify(success=False, stale=True, error="会话已更换或过期，请重新打开页面"), 409
        if g.token in _clients:
            g.client = _clients[g.token]
            g.client.touched = now
        else:
            if len(_clients) >= 2048:
                return jsonify(success=False, error="当前会话较多，请稍后重试"), 503
            expired_mobile = g.mobile and bool(g.token)
            _rotate(Client())
            if expired_mobile and request.method not in {"GET", "HEAD", "OPTIONS"}:
                return _error("会话已过期，请先解锁个人档案或重新提问", 401)


@profiles.after_app_request
def keep_session(response):
    if not request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if getattr(g, "rotated", False):
        if g.mobile:
            response.headers["X-Health-Session"] = g.token
        else:
            response.headers["X-Health-View"] = g.client.view
            response.set_cookie(COOKIE, g.token, httponly=True, secure=request.is_secure, samesite="Strict")
    if response.status_code == 409 and not hasattr(g, "client"):
        response.headers["X-Health-Stale"] = "1"
    return response


@contextmanager
def database():
    path = Path(current_app.config["HEALTH_DB"])
    path.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(path, timeout=5)
    try:
        with db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("CREATE TABLE IF NOT EXISTS users (uid BLOB PRIMARY KEY, salt BLOB, verifier BLOB)")
            db.execute("CREATE TABLE IF NOT EXISTS records (uid BLOB, rid TEXT, value BLOB, PRIMARY KEY(uid,rid))")
            db.execute("CREATE TABLE IF NOT EXISTS memories (uid BLOB, mid TEXT, value BLOB, PRIMARY KEY(uid,mid))")
            db.execute("CREATE TABLE IF NOT EXISTS preferences (uid BLOB PRIMARY KEY, value BLOB)")
            db.execute("CREATE TABLE IF NOT EXISTS jobs (uid BLOB, jid TEXT, value BLOB, PRIMARY KEY(uid,jid))")
            db.execute("CREATE TABLE IF NOT EXISTS originals (uid BLOB, did TEXT, token BLOB, value BLOB, PRIMARY KEY(uid,did), UNIQUE(uid,token))")
            db.execute("CREATE TABLE IF NOT EXISTS library (uid BLOB, did TEXT, value BLOB, PRIMARY KEY(uid,did))")
            yield db
    finally:
        db.close()


def _seal(key, payload, binding):
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, payload, binding)


def _open(key, value, binding):
    return AESGCM(key).decrypt(value[:12], value[12:], binding)


def _error(text, status=400):
    return jsonify(success=False, error=text), status


def _read_record(db, uid, key, rid):
    if not isinstance(rid, str) or len(rid) > 64:
        raise ValueError
    row = db.execute("SELECT value FROM records WHERE uid=? AND rid=?", (uid, rid)).fetchone()
    if not row:
        raise ValueError
    return json.loads(_open(key, row[0], uid + rid.encode()))


@profiles.post("/api/records/draft")
def comparison_draft():
    """用户主动选中两条同项记录。仅预填，不触发模型请求。"""
    uid, key = g.client.account, g.client.key
    if not uid:
        return _error("请先解锁个人档案", 401)
    ids = _body().get("ids") if request.is_json else request.form.getlist("rid")
    if not isinstance(ids, list) or len(ids) != 2 or ids[0] == ids[1]:
        return _error("请选择两条记录")
    with database() as db:
        try:
            rows = [_read_record(db, uid, key, i) for i in ids]
        except (ValueError, InvalidTag):
            return _error("记录不存在或无法读取", 404)
    old, new = sorted(rows, key=lambda x: x["date"])
    if old["code"] != new["code"] or old["unit"] != new["unit"] or old["date"] == new["date"]:
        return _error("请选择不同日期、同一项目、相同单位的记录")
    name = CATALOG[old["code"]][0]
    text = (f"请对比同一人的两次记录，上次{name} {old['value']} {old['unit']}，"
            f"本次{name} {new['value']} {new['unit']}。请计算变化量并说明比较的局限。")
    if request.is_json:
        return jsonify(success=True, draft=text)
    from personal import page
    return page(record_draft=text)


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@profiles.route("/api/profile", methods=["GET", "POST"])
def profile():
    if request.method == "GET":
        return jsonify(success=True, unlocked=bool(g.client.account),
                       catalog=[{"code": code, "name": item[0], "units": item[1]}
                                for code, item in CATALOG.items()])
    data = _body()
    action = data.get("action")
    if action == "lock":
        _rotate(Client())
        return jsonify(success=True, unlocked=False)
    if action not in ("create", "unlock"):
        return _error("请选择新建、解锁或锁定")
    name, password = data.get("name"), data.get("password")
    if not isinstance(name, str) or not isinstance(password, str):
        return _error("请输入档案代号和独立口令")
    name = unicodedata.normalize("NFKC", name).strip().casefold()
    if not 2 <= len(name) <= 64 or not 10 <= len(password) <= 200:
        return _error("代号需 2 至 64 字，口令需 10 至 200 字")
    uid = hashlib.sha256(name.encode()).digest()
    now = time.monotonic()
    with _lock:
        for account, timestamps in list(_failures.items()):
            while timestamps and now - timestamps[0] > 300:
                timestamps.popleft()
            if not timestamps:
                _failures.pop(account)
        if len(_failures[uid]) >= 6:
            return _error("尝试次数过多，请稍后重试", 429)
        _failures[uid].append(now)
    with database() as db:
        row = db.execute("SELECT salt,verifier FROM users WHERE uid=?", (uid,)).fetchone()
        salt = row[0] if row else secrets.token_bytes(16)
        key = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=2, dklen=32, maxmem=64*1024*1024)
        if action == "create":
            try:
                db.execute("INSERT INTO users VALUES (?,?,?)", (uid, salt, _seal(key, b"profile", uid)))
            except sqlite3.IntegrityError:
                return _error("此代号无法新建，请换一个或解锁已有档案", 409)
        else:
            try:
                if not row or _open(key, row[1], uid) != b"profile":
                    raise InvalidTag
            except InvalidTag:
                return _error("代号或口令不正确", 401)
    with _lock:
        _failures.pop(uid, None)
        _rotate(Client(uid, key, connection=g.client.connection if not g.client.account else None))
    return jsonify(success=True, unlocked=True)


@profiles.post("/api/report/preview")
def preview():
    try:
        return jsonify(success=True, **report_drafts(_body().get("text")))
    except ValueError as exc:
        return _error(str(exc))


@profiles.route("/api/records", methods=["GET", "POST"])
@profiles.route("/api/records/<rid>", methods=["PUT", "DELETE"])
def records(rid=None):
    uid, key = g.client.account, g.client.key
    if not uid:
        return _error("请先解锁个人档案", 401)
    data = _body()
    if request.method != "GET" and data.get("confirmed") is not True:
        return _error("请先确认本次操作")
    with database() as db:
        if request.method == "GET":
            rows = []
            for ident, value in db.execute("SELECT rid,value FROM records WHERE uid=?", (uid,)):
                try:
                    item = json.loads(_open(key, value, uid + ident.encode()))
                except (InvalidTag, ValueError):
                    return _error("记录完整性校验失败", 409)
                rows.append(dict(item, id=ident))
            return jsonify(success=True, records=sorted(rows, key=lambda r: r["date"], reverse=True))
        if request.method == "DELETE":
            if not db.execute("DELETE FROM records WHERE uid=? AND rid=?", (uid, rid)).rowcount:
                return _error("记录不存在", 404)
            db.commit()
            invalidate_consultations(uid)
            return jsonify(success=True)
        batch = [data.get("record")] if rid else data.get("records")
        if not isinstance(batch, list) or not 1 <= len(batch) <= 80:
            return _error("每次请确认 1 至 80 条记录")
        try:
            clean = [validate_record(row) for row in batch]
        except ValueError as exc:
            return _error(str(exc))
        db.execute("BEGIN IMMEDIATE")
        if not rid and db.execute("SELECT count(*) FROM records WHERE uid=?", (uid,)).fetchone()[0] + len(clean) > MAX_RECORDS:
            return _error("档案记录过多，请先整理")
        for row in clean:
            ident = rid or secrets.token_urlsafe(16)
            body = _seal(key, json.dumps(row, ensure_ascii=False).encode(), uid + ident.encode())
            if rid:
                if not db.execute("UPDATE records SET value=? WHERE uid=? AND rid=?", (body, uid, rid)).rowcount:
                    return _error("记录不存在", 404)
            else:
                db.execute("INSERT INTO records VALUES (?,?,?)", (uid, ident, body))
    invalidate_consultations(uid)
    return jsonify(success=True, saved=len(clean))
