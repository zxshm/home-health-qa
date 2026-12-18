"""私人咨询接口。长期记忆由用户确认，临时会话与原聊天历史隔离。"""
import json
import secrets
from datetime import date, timedelta

from cryptography.exceptions import InvalidTag
from flask import Blueprint, current_app, g, jsonify, render_template, request

import profiles
from consultation import consult, KINDS, Stale
from measurements import validate_record
from profiles import _body, _error, _open, _seal, database


personal = Blueprint("personal", __name__, url_prefix="/api/personal")


@personal.before_request
def require_view():
    if not g.mobile and request.headers.get("X-Health-View") != g.client.view:
        return _error("请从当前页面重新进入", 403)


def page():
    return render_template("personal.html", kinds=KINDS,
                           online=bool(current_app.config["PERSONAL_MODEL"]()))


def active(revision):
    with profiles._lock:
        return profiles._clients.get(g.token) is g.client and revision == g.client.revision


def unpack(mid, blob):
    data = json.loads(_open(g.client.key, blob, g.client.account + b":memory:" + mid.encode()))
    if data["kind"] == "plan":
        today = date.today()
        data["days"] = [d for d in data.get("days", []) if (today - timedelta(days=6)).isoformat() <= d <= today.isoformat()]
        data["today"] = today.isoformat() in data["days"]
    return dict(data, id=mid)


def memories():
    with database() as db:
        rows = db.execute("SELECT mid,value FROM memories WHERE uid=? ORDER BY rowid DESC", (g.client.account,))
        return [unpack(mid, blob) for mid, blob in rows]


def measurements():
    uid = g.client.account
    with database() as db:
        for rid, blob in db.execute("SELECT rid,value FROM records WHERE uid=?", (uid,)):
            yield json.loads(_open(g.client.key, blob, uid + rid.encode()))


@personal.route("/memory", methods=["GET", "POST"])
@personal.route("/memory/<mid>", methods=["PUT", "DELETE", "PATCH"])
def memory(mid=None):
    uid, revision = g.client.account, g.client.revision
    if not uid:
        return _error("请先解锁档案", 401)
    if request.method == "GET":
        items = memories()
        if not active(revision):
            return _error("资料已更换，请刷新", 409)
        return jsonify(success=True, items=items)
    body = _body()
    if body.get("confirmed") is not True:
        return _error("请明确确认操作")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if not active(revision):
            return _error("资料已更换，请刷新", 409)
        if mid:
            row = db.execute("SELECT value FROM memories WHERE uid=? AND mid=?", (uid, mid)).fetchone()
            if not row:
                return _error("记忆不存在", 404)
        elif db.execute("SELECT COUNT(*) FROM memories WHERE uid=?", (uid,)).fetchone()[0] >= 60:
            return _error("最多保存 60 条，请先整理")
        if request.method == "DELETE":
            db.execute("DELETE FROM memories WHERE uid=? AND mid=?", (uid, mid))
        else:
            if request.method == "PATCH":
                item = unpack(mid, row[0])
                if item["kind"] != "plan" or type(body.get("done")) is not bool:
                    return _error("只能为计划打卡")
                days = set(item["days"])
                (days.add if body["done"] else days.discard)(date.today().isoformat())
                item = dict(kind="plan", text=item["text"], date=item["date"], days=sorted(days))
            else:
                kind, text = body.get("kind"), body.get("text")
                if not isinstance(kind, str) or kind not in KINDS or not isinstance(text, str) or not 1 <= len(text.strip()) <= 400:
                    return _error("请选择记忆类型并填写 1 至 400 字")
                item = dict(kind=kind, text=text.strip(), date=date.today().isoformat())
            mid = mid or secrets.token_urlsafe(16)
            blob = _seal(g.client.key, json.dumps(item, ensure_ascii=False).encode(), uid + b":memory:" + mid.encode())
            db.execute("INSERT OR REPLACE INTO memories VALUES (?,?,?)", (uid, mid, blob))
    profiles.invalidate_consultations(uid)
    return jsonify(success=True, id=mid)


@personal.errorhandler(InvalidTag)
def corrupt(_):
    return _error("资料完整性校验失败，请检查档案", 409)


@personal.delete("/chat/<sid>")
def forget(sid):
    with profiles._lock:
        g.client.consultations.pop(sid, None)
    return jsonify(success=True)


@personal.post("/chat")
def chat():
    body = _body()
    question, scope, sid = body.get("question"), body.get("scope", []), body.get("session_id", "")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 800 or not isinstance(sid, str):
        return _error("请输入 1 至 800 字的问题")
    if not isinstance(scope, list) or len(scope) > 12 or not all(
            isinstance(k, str) and k in (*KINDS, "records", "phone") for k in scope):
        return _error("授权范围无效")
    scope = frozenset(scope)
    if scope - {"phone"} and not g.client.account:
        return _error("请先解锁档案", 401)
    phone = body.get("phone", [])
    if not isinstance(phone, list) or len(phone) > 21 or (phone and "phone" not in scope):
        return _error("请检查本机数据授权或条数")
    try:
        phone = [validate_record(item) for item in phone]
    except ValueError as exc:
        return _error(str(exc))
    with profiles._lock:
        client, token = g.client, g.token
        pool, revision = client.consultations, client.revision
        old = pool.get(sid)
        if sid and (not old or old[0] != scope):
            return _error("授权或资料已变化，请新建咨询", 409)
        history = old[1] if old else []

    def current():
        with profiles._lock:
            return (g.client is client and token == g.token and active(revision)
                    and (not sid or pool.get(sid) is old))

    try:
        result = consult(question.strip(), history, scope, memories, measurements, phone,
                         current_app.config["PERSONAL_SEARCH"](), current_app.config["PERSONAL_MODEL"](),
                         current)
    except Stale:
        return _error("会话或资料已更换，请重新提问", 409)
    with profiles._lock:
        if not current():
            return _error("咨询已变化，请重新提问", 409)
        # 只保留用户最近四次提问，下一轮重新检索，不重放模型的推测或旧档案。
        if result["mode"] == "待确认记忆":
            # 未保存的记忆请求不混入后续模型上下文。
            return jsonify(success=True, session_id=sid, **result)
        if result["mode"] == "对象核对":
            pool.pop(sid, None)
            sid = ""
        else:
            if not sid and len(pool) >= 8:
                pool.pop(next(iter(pool)))
            sid = sid or secrets.token_urlsafe(18)
            pool[sid] = (scope, (history + [question.strip()])[-4:])
    return jsonify(success=True, session_id=sid, **result)
