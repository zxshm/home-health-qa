"""私人咨询接口。长期记忆由用户确认，临时会话与原聊天历史隔离。"""
import csv
import io
import json
import secrets
import routine
from medical_terms import CATALOG

from cryptography.exceptions import InvalidTag
from flask import Blueprint, current_app, g, jsonify, render_template, request

import profiles
import companion
import desktop_reminders
import clock_reminders
import personal_library
import skill_library
import care
from consultation import consult, KINDS, Stale
from measurements import validate_record
from profiles import _body, _error, _open, _seal, database


personal = Blueprint("personal", __name__, url_prefix="/api/personal")


personal.after_request(desktop_reminders.reconcile)


@personal.before_request
def require_view():
    if not g.mobile and request.headers.get("X-Health-View") != g.client.view:
        return _error("请从当前页面重新进入", 403)


def page(record_draft=""):
    return render_template("personal.html", kinds=KINDS,record_draft=record_draft,
                           online=bool(current_app.config["PERSONAL_MODEL"]()))


def active(revision):
    with profiles._lock:
        return profiles._clients.get(g.token) is g.client and revision == g.client.revision


def unpack(mid, blob):
    return json.loads(_open(g.client.key, blob, g.client.account + b":memory:" + mid.encode()))


def display(mid, blob):
    item = unpack(mid, blob)
    item.pop("previous", None)
    item.pop("stamp", None)
    item.pop("slot", None)
    return dict(routine.plan_view(item) if item["kind"] == "plan" else item, id=mid)


@personal.route("/settings", methods=["GET", "POST"])
def settings():
    return companion.settings(_body() if request.method == "POST" else None)


@personal.get("/skills")
def skills():
    from consult_skills import SKILLS

    return jsonify(
        success=True,
        skills=skill_library.discover(),
        tools={name: s.description for name, s in SKILLS.items()},
    )


@personal.post("/attachments")
def attachments_chat():
    import attachments

    try:
        body = json.loads(request.form.get("body", "{}"))
    except ValueError:
        return _error("请检查问题格式")
    files = request.files.getlist("files")
    if not isinstance(body, dict) or not files:
        return _error("请添加附件")
    if not body.get("question"):
        body["question"] = attachments.DEFAULT_QUESTION
    return companion.chat(body, files)


@personal.get("/original/<did>")
def original(did):
    from flask import Response

    uid, key = g.client.account, g.client.key
    if not uid:
        return _error("请先解锁档案", 401)
    with database() as db:
        row = db.execute("SELECT value FROM originals WHERE uid=? AND did=?", (uid, did)).fetchone()
        if not row:
            return _error("原件不存在", 404)
        raw = _open(key, row[0], uid + b":original:" + did.encode())
    return Response(
        raw,
        mimetype="application/octet-stream",
        headers={
            "Content-Disposition": "attachment",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@personal.route("/library", methods=["GET", "POST"])
def library():
    if not g.client.account:
        return _error("请先解锁档案", 401)
    if request.method == "GET":
        with database() as db:
            return jsonify(
                success=True,
                items=[
                    dict(id=d["id"], title=d["title"], count=len(d["pages"]), original=d.get("original"))
                    for d in personal_library.documents(db)
                ],
            )
    if "file" in request.files:
        try:
            pages = personal_library.preview(request.files["file"])
        except Exception:
            return _error("无法解析。请选择未加密 PDF 或 UTF-8 文本，扫描件请改用图片识别。")
        if sum(map(len, pages)) > 100000:
            return _error("资料超出十万字。")
        return jsonify(success=True, pages=pages)
    data = _body()
    if data.get("confirmed") is not True:
        return _error("请核对后确认。")
    try:
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            with profiles._lock:
                if not active(g.client.revision):
                    return _error("档案已锁定", 409)
                personal_library.change(db, data)
                db.commit()
                profiles.invalidate_consultations(g.client.account)
    except ValueError as e:
        return _error(str(e))
    return jsonify(success=True)


@personal.route("/jobs", methods=["GET", "POST"])
def jobs():
    if not g.client.account:
        return _error("请先解锁档案", 401)
    revision = g.client.revision
    if request.method == "GET":
        return jsonify(
            success=True,
            jobs=[{k: v for k, v in j.items() if k != "provider"} for j in clock_reminders.listing()],
            now=routine.now().isoformat(timespec="minutes"),
        )
    data = _body()
    if data.get("confirmed") is not True:
        return _error("请确认任务操作")
    action = data.get("action")
    if action not in ("create", *clock_reminders.ACTIONS):
        return _error("未知任务操作")
    proposal = dict(action=action, id=data.get("id"), version=data.get("version"))
    if action == "create":
        proposal.pop("id")
    elif not isinstance(data.get("id"), str):
        return _error("任务无效")
    try:
        if action in ("create", "edit"):
            cfg = companion.preferences()
            if cfg["mode"] == "temporary" or data.get("job_type") == "agent" and cfg["mode"] != "private":
                return _error("请先开启档案咨询，定时调用模型需选择结合档案。")
            proposal.update(
                clock_reminders.draft(
                    start=data.get("start", ""),
                    **{key: data[key] for key in ("task", "cadence", "when", "job_type")},
                )
            )
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            with profiles._lock:
                if not active(revision):
                    raise Stale
                message = clock_reminders.apply(db, proposal)
                db.commit()
    except (KeyError, TypeError, AttributeError, Stale):
        return _error("请重新核对任务参数")
    except ValueError as e:
        return _error(str(e))
    return jsonify(success=True, message=message)


@personal.get("/due")
def due():
    return companion.due_prompt()


@personal.get("/progress/<rid>")
def progress(rid):
    return companion.progress(rid)


@personal.delete("/progress/<rid>")
def cancel_turn(rid):
    return companion.cancel(rid)


@personal.post("/undo")
def undo():
    return companion.undo(_body())


@personal.post("/import")
def import_preview():
    """只解析用户选择的标准四列文件，原始文件不落库。"""
    if not g.client.account:
        return _error("请先解锁档案", 401)
    revision = g.client.revision
    text = _body().get("text")
    if not isinstance(text, str) or not 1 <= len(text.encode("utf-8", errors="surrogatepass")) <= 64000:
        return _error("请选择不超过 64 KB 的 UTF-8 CSV 文件")
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), strict=True)
    labels = {v[0]: k for k, v in CATALOG.items()}
    labels.update({"步数": "STEPS", "睡眠": "SLEEP", "血氧": "SPO2", "血糖": "GLU"})
    existing = {(row["date"], row["code"], row["unit"]) for row in measurements()}
    rows, skipped = [], []
    try:
        if next(reader, []) not in (["日期", "指标", "数值", "单位"], ["date", "code", "value", "unit"]):
            return _error("首行应为 日期,指标,数值,单位 或 date,code,value,unit")
        for line in reader:
            if not line:
                continue
            if len(line) != 4:
                return _error(f"第 {reader.line_num} 行必须只有四列")
            day, label, value, unit = (x.strip() for x in line)
            code = labels.get(label, label.upper())
            row = validate_record(dict(date=day, code=code, value=value, unit=unit))
            key = (day, code, row["unit"])
            if key in existing:
                skipped.append(reader.line_num)
                continue
            rows.append(dict(row, line=reader.line_num))
            existing.add(key)
            if len(rows) > 80:
                return _error("每批最多 80 条新记录，请分批处理")
    except (ValueError, csv.Error) as error:
        return _error(f"第 {reader.line_num} 行无法导入，请检查格式和单位。" + (str(error) if isinstance(error, ValueError) else ""))
    if not active(revision):
        return _error("资料已更换，请刷新", 409)
    return jsonify(success=True, rows=rows, skipped=skipped)


@personal.get("/week/<code>")
def week(code):
    if not g.client.account:
        return _error("请先解锁档案", 401)
    if code not in CATALOG:
        return _error("未知指标")
    revision = g.client.revision
    result = routine.week_report(measurements(), code)
    if not active(revision):
        return _error("资料已更换，请刷新", 409)
    return jsonify(success=True, **result)


def memories():
    with database() as db:
        rows = db.execute("SELECT mid,value FROM memories WHERE uid=? ORDER BY rowid DESC", (g.client.account,))
        return [display(mid, blob) for mid, blob in rows]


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
        return jsonify(success=True, items=items, serverTime=routine.now().isoformat(timespec="minutes"))
    body = _body()
    notice = None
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
            item = unpack(mid, row[0]) if mid else {}
            if request.method == "PUT":
                item.pop("checkin", None)
            for field in ("previous", "stamp", "slot", "auto", "expires", "semantic"):
                item.pop(field, None)
            if body.get("action") in ("schedule", "cancel"):
                item.pop("adaptive", None)
            try:
                if request.method == "PATCH":
                    if (body.get("action") == "review" and item.get("adaptive")
                            and item.get("kind") == "plan" and isinstance(body.get("note", ""), str)):
                        interval, _ = care.adapt(routine.plan_view(item), body.get("outcome"), body.get("note", ""))
                        item["repeat"] = interval if companion.preferences()["follow"] else 0
                    notice = routine.update_plan(item, body)
                else:
                    kind, text = body.get("kind"), body.get("text")
                    if (not isinstance(kind, str) or kind not in KINDS or not isinstance(text, str)
                            or not 1 <= len(text.strip()) <= 400):
                        return _error("请选择记忆类型并填写 1 至 400 字")
                    if item.get("kind") == "plan" and kind != "plan":
                        return _error("为保留打卡和随访，请新建其他类型的记忆")
                    if kind != "plan" or item.get("kind") != "plan":
                        item = dict(kind=kind, date=routine.now().date().isoformat())
                    item["text"] = text.strip()
                    if "schedule" in body:
                        if kind != "plan" or mid:
                            return _error("请在对应的计划中单独设置随访")
                        routine.schedule(item, body["schedule"])
            except ValueError as error:
                return _error(str(error))
            mid = mid or secrets.token_urlsafe(16)
            blob = _seal(g.client.key, json.dumps(item, ensure_ascii=False).encode(), uid + b":memory:" + mid.encode())
            db.execute("INSERT OR REPLACE INTO memories VALUES (?,?,?)", (uid, mid, blob))
    profiles.invalidate_consultations(uid)
    return jsonify(success=True, id=mid, notice=notice)


@personal.errorhandler(InvalidTag)
def corrupt(_):
    return _error("资料完整性校验失败，请检查档案", 409)


@personal.delete("/chat/<sid>")
def forget(sid):
    with profiles._lock:
        g.client.consultations.pop(sid, None)
        g.client.dialogs.pop(sid, None)
    return jsonify(success=True)


@personal.post("/chat")
def chat():
    body = _body()
    if body.get("assistant") is True:
        return companion.chat(body)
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
        result = consult(question.strip(), history, scope, companion.get_items, measurements, phone,
                         current_app.config["PERSONAL_SEARCH"](),
                         None if companion.preferences()["mode"] == "local" else current_app.config["PERSONAL_MODEL"](),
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
