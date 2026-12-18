"""独立于行动计划的加密任务。只处理模型或表单提供的结构化参数。"""

from datetime import datetime, timedelta
import json
import re
import secrets
import threading
import time

from flask import g
import profiles
import routine

DAYS = "一二三四五六日"
KINDS = {"notify": "提醒", "weekly": "健康周报", "agent": "定时咨询"}
ACTIONS = {"pause": "暂停", "resume": "恢复", "delete": "删除", "edit": "修改", "read": "标为已读"}
_worker_lock = threading.Lock()


def parse_schedule(cadence, when, start=""):
    now = routine.now()
    if not all(isinstance(s, str) for s in (cadence, when, start)):
        raise ValueError("请检查任务时间参数。")
    if cadence == "once":
        try:
            due = datetime.strptime(when, "%Y-%m-%dT%H:%M")
        except ValueError:
            raise ValueError("请确认具体日期和时间。") from None
        if not now < due <= now + timedelta(days=366):
            raise ValueError("单次任务请设置在未来一年内。")
        return [], due
    if cadence == "daily":
        cadence = "1234567"
    elif cadence == "weekdays":
        cadence = "12345"
    if not re.fullmatch("[1-7]{1,7}", cadence):
        raise ValueError("请选择每天、工作日或具体的星期。")
    days = sorted(set(map(int, cadence)))
    try:
        clock = datetime.strptime(when, "%H:%M").time()
        first = datetime.strptime(start, "%Y-%m-%d").date() if start else now.date()
    except ValueError:
        raise ValueError("请核对开始日期和时间。") from None
    if first > now.date() + timedelta(days=366):
        raise ValueError("请在未来一年内开始。")
    return days, next_time(days, datetime.combine(max(first, now.date()), clock), now)


def next_time(days, due, after):
    """保持原始本地钟点。错过多个周期只补处理一次。"""
    if not days:
        return due if due > after else None
    day = max(due.date(), after.date())
    for i in range(8):
        candidate = datetime.combine(day + timedelta(days=i), due.time())
        if candidate > after and candidate.isoweekday() in days:
            return candidate


def label(job):
    days, at = job["days"], job["at"]
    prefix = (
        (
            "每天"
            if len(days) == 7
            else "工作日" if days == [1, 2, 3, 4, 5] else "每周" + "、".join(DAYS[d - 1] for d in days)
        )
        if days
        else at[:10]
    )
    return f"{prefix} {at[-5:]} · {job['task']}"


def draft(task, cadence, when, job_type="notify", start=""):
    if not isinstance(task, str) or not isinstance(job_type, str):
        raise ValueError("请检查任务参数。")
    task = task.strip()
    if not 1 <= len(task) <= 140 or "\n" in task or job_type not in KINDS:
        raise ValueError("请确认任务名称和类型。")
    days, due = parse_schedule(cadence, when, start)
    item = dict(task=task, days=days, at=due.isoformat(timespec="minutes"), job_type=job_type)
    return dict(kind="reminder", text=label(item), job=item)


def load(db, client):
    uid = client.account
    return {
        jid: json.loads(profiles._open(client.key, blob, uid + b":job:" + jid.encode()))
        for jid, blob in db.execute("SELECT jid,value FROM jobs WHERE uid=?", (uid,))
    }


def listing():
    with profiles.database() as db:
        jobs = load(db, g.client)
    return sorted([dict(job, id=jid, label=label(job)) for jid, job in jobs.items()], key=lambda x: x["at"])


def store(db, client, jid, job):
    job["version"] = secrets.token_urlsafe(10)
    blob = profiles._seal(
        client.key, json.dumps(job, ensure_ascii=False).encode(), client.account + b":job:" + jid.encode()
    )
    db.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?)", (client.account, jid, blob))


def apply(db, proposal):
    """所有写操作由确认入口调用。版本校验阻止旧卡片覆盖新任务。"""
    jobs = load(db, g.client)
    action = proposal.get("action", "create")
    jid = proposal.get("id") or secrets.token_urlsafe(12)
    current = jobs.get(jid)
    if action == "create" and current:
        raise ValueError("任务已存在。")
    if action != "create" and (not current or current["version"] != proposal.get("version")):
        raise ValueError("任务已变化，请重新查看。")
    if action == "delete":
        db.execute("DELETE FROM jobs WHERE uid=? AND jid=?", (g.client.account, jid))
        return "已删除任务，" + label(current)
    if action in ("create", "edit"):
        if action == "create" and len(jobs) >= 48:
            raise ValueError("任务数量已达上限，请先整理。")
        new = proposal["job"]
        if datetime.fromisoformat(new["at"]) <= routine.now():
            raise ValueError("确认时首次时间已过，请重新设置。")
        if any(
            k != jid and j["status"] != "done" and label(j) == label(new) and j["job_type"] == new["job_type"]
            for k, j in jobs.items()
        ):
            raise ValueError("已有相同任务，没有重复创建。")
        from companion import provider

        current = dict(
            new,
            status="active",
            runs=current["runs"] if current else [],
            unread=False,
            provider=provider() if new["job_type"] == "agent" else "",
        )
    elif action == "pause" and current["status"] == "active":
        current["status"] = "paused"
    elif action == "resume" and current["status"] == "paused":
        due = next_time(current["days"], datetime.fromisoformat(current["at"]), routine.now())
        if not due:
            raise ValueError("时间已经过去，请先修改时间。")
        current.update(status="active", at=due.isoformat(timespec="minutes"))
    elif action == "read":
        current["unread"] = False
    else:
        raise ValueError("任务当前状态不支持这个操作。")
    store(db, g.client, jid, current)
    message = "已" + ACTIONS.get(action, "创建") + "任务，" + label(current) + "。"
    if current["status"] == "active" and action != "read":
        message += "下一次 " + current["at"].replace("T", " ") + "。"
    return message


def notification_times(jobs, now):
    stamps = set()
    for item in jobs:
        if item["status"] != "active":
            continue
        due = next_time(item["days"], datetime.fromisoformat(item["at"]), now)
        for _ in range(30):
            if not due:
                break
            stamps.add(int(due.timestamp()))
            due = next_time(item["days"], due, due)
    return sorted(stamps)


def run_due(execute, check):
    """同一进程串行执行，外部调用不持有数据库锁。失败写入记录，不重复发送。"""
    if not _worker_lock.acquire(blocking=False):
        return
    try:
        for job in listing():
            check()
            due = datetime.fromisoformat(job["at"])
            if job["status"] != "active" or due > routine.now():
                continue
            try:
                result = execute(job)
                success = True
            except Exception:
                result = "执行失败，请核对模型连接、任务内容及档案授权。"
                success = False
            with profiles.database() as db:
                db.execute("BEGIN IMMEDIATE")
                with profiles._lock:
                    check()
                    item = load(db, g.client).get(job["id"])
                    if not item or item["version"] != job["version"]:
                        continue
                    item["runs"] = (
                        item["runs"]
                        + [
                            dict(
                                scheduled=item["at"],
                                at=routine.now().isoformat(timespec="minutes"),
                                ok=success,
                                result=result[:2400],
                            )
                        ]
                    )[-20:]
                    item["unread"] = True
                    following = next_time(item["days"], due, routine.now())
                    if following:
                        item["at"] = following.isoformat(timespec="minutes")
                    else:
                        item["status"] = "done"
                    store(db, g.client, job["id"], item)
                    db.commit()
    finally:
        _worker_lock.release()


def start(app):
    """只使用已经解锁且未过期的本机会话，不延长会话，不在磁盘上保留解密密钥。"""
    from companion import execute_scheduled, preferences

    def loop():
        while True:
            time.sleep(10)
            with profiles._lock:
                clients = list(profiles._clients.items())
            for token, client in clients:
                if not client.account or time.monotonic() - client.touched > profiles.LIFETIME:
                    continue
                if not client.turning.acquire(blocking=False):
                    continue
                try:
                    with app.test_request_context("/"):
                        g.client, g.token, g.mobile = client, token, False
                        revision = client.revision

                        def check():
                            with profiles._lock:
                                if (
                                    profiles._clients.get(token) is not client
                                    or revision != client.revision
                                    or time.monotonic() - client.touched > profiles.LIFETIME
                                ):
                                    raise RuntimeError("会话已失效")

                        check()
                        if preferences()["mode"] != "temporary":
                            run_due(lambda job: execute_scheduled(job, check), check)
                except Exception:
                    app.logger.warning("任务检查中断，下一轮重新核对会话")
                finally:
                    client.turning.release()

    threading.Thread(target=loop, daemon=True, name="health-scheduler").start()
