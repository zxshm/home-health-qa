"""随访和周回顾。日期按后端本地时间，计划、反馈和打卡在同一条加密记忆中。"""
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
import re
import secrets

from daily import urgent_daily
from evidence import urgent_notice
from medical_terms import CATALOG


OUTCOMES = {"better": "有所改善", "same": "没有明显变化", "worse": "情况变差", "unsure": "还不确定"}
PERIODS = (0, 1, 3, 7, 14, 30)
TOPICS = (
    ("睡眠", r"睡|作息|早起|熬夜|犯困|咖啡", "入睡、夜间醒来和白天的精神，哪一项有变化？"),
    ("活动", r"运动|步行|散步|走路|锻炼|健身|跑步", "活动后感觉如何，有没有疼痛或其他不适？"),
    ("饮食", r"三餐|饮食|早餐|午餐|晚餐|饮料|减脂|减重", "进餐规律和饥饿感有什么变化，哪一步最难坚持？"),
    ("头痛", r"头痛|头疼", "头痛的频率、持续时间或伴随不适有变化吗？"),
    ("血压", r"血压", "最近测量时的时间、姿势和身体感受有变化吗？"),
    ("压力", r"压力|放松|焦虑", "最近的压力和日常活动受影响的程度有变化吗？"),
)


def now():
    return datetime.now().replace(second=0, microsecond=0)


def topic_for(text):
    for label, regex, prompt in TOPICS:
        if re.search(regex, text):
            return label, prompt
    return "日常", "和上次相比，身体感受或执行计划的难度有变化吗？"


def window(days, today):
    return sorted({day for day in days if (today - timedelta(days=6)).isoformat() <= day <= today.isoformat()})


def plan_view(item):
    """返回前端所需的滚动窗口，避免打卡时将历史截短。"""
    at = now()
    today = at.date()
    days = item.get("days", [])
    recent = window(days, today)
    previous = window(days, today - timedelta(days=7))
    due = item.get("due", "")
    label, prompt = topic_for(item["text"])
    result = dict(item, days=recent, today=today.isoformat() in recent, previous=len(previous),
                  dates=[(today - timedelta(days=i)).isoformat() for i in reversed(range(7))],
                  prompt=prompt, topic=label, due=due, repeat=item.get("repeat", 0),
                  pending=bool(due and due <= at.isoformat(timespec="minutes")),
                  dueEpoch=int(datetime.fromisoformat(due).timestamp()) if due else 0,
                  reviews=item.get("reviews", []), cycle=item.get("cycle", ""))
    result["topic"] = item.get("category", label)
    result["prompt"] = next((prompt for name,_,prompt in TOPICS if name==result["topic"]), prompt)
    result["summary"] = f"近 7 天打卡 {len(recent)} 天，前 7 天记录 {len(previous)} 天"
    if result["reviews"]:
        last = result["reviews"][-1]
        result["summary"] += f"。{last['at'][:10]} 自评{last['label']}"
    return result


def set_due(item, when, repeat):
    item.update(due=when.isoformat(timespec="minutes") if when else "",
                repeat=repeat, cycle=secrets.token_urlsafe(12))


def schedule(item, data):
    if not isinstance(data, dict) or data.get("consent") is not True:
        raise ValueError("请明确同意开启随访")
    at = now()
    repeat = data.get("repeat", 0)
    if type(repeat) is not int or repeat not in PERIODS:
        raise ValueError("随访间隔无效")
    if "afterDays" in data:
        days = data["afterDays"]
        if type(days) is not int or days not in PERIODS:
            raise ValueError("首次随访日期无效")
        when = at + timedelta(days=days)
    else:
        raw = data.get("due")
        if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", raw):
            raise ValueError("请选择随访时间")
        try:
            when = datetime.fromisoformat(raw)
        except ValueError:
            raise ValueError("请检查随访日期和时间") from None
    if not at <= when <= at + timedelta(days=366):
        raise ValueError("请设置现在至未来一年内的随访时间")
    set_due(item, when, repeat)


def update_plan(item, body):
    if item["kind"] != "plan":
        raise ValueError("只能为行动计划打卡或随访")
    at = now()
    action = body.get("action", "check")
    if action == "check":
        if type(body.get("done")) is not bool:
            raise ValueError("请确认打卡状态")
        days = set(item.get("days", []))
        (days.add if body["done"] else days.discard)(at.date().isoformat())
        item["days"] = sorted(days)
        return
    if body.get("cycle") != item.get("cycle", ""):
        raise ValueError("随访已更新，请刷新后重试")
    if action == "schedule":
        schedule(item, body.get("schedule"))
        return
    if not item.get("due"):
        raise ValueError("当前没有待处理的随访")
    if action == "cancel":
        set_due(item, None, 0)
        return
    if datetime.fromisoformat(item["due"]) > at:
        raise ValueError("尚未到随访时间")
    if action == "snooze":
        set_due(item, at + timedelta(days=1), item.get("repeat", 0))
        return
    outcome, note = body.get("outcome"), body.get("note", "")
    if (action != "review" or not isinstance(outcome, str) or outcome not in OUTCOMES
            or not isinstance(note, str) or len(note.strip()) > 240):
        raise ValueError("请选择变化情况，补充说明最多 240 字")
    notice = urgent_notice(note) or urgent_daily(note)
    if not notice and outcome == "worse":
        notice = "你反馈情况变差，请及时就医评估，不要等到下次随访。"
    if not notice:
        notice = "已记录本次感受。若症状持续或加重，请及时就医。"
    entry = dict(at=at.isoformat(timespec="minutes"), label=OUTCOMES[outcome], outcome=outcome,
                 note=note.strip(), count=len(window(item.get("days", []), at.date())), guidance=notice)
    item["reviews"] = (item.get("reviews", []) + [entry])[-60:]
    repeat = item.get("repeat", 0)
    # 周期随访以本次实际回应为起点，避免补发积压的提醒。
    set_due(item, at + timedelta(days=repeat) if repeat else None, repeat)
    return notice


def week_report(rows, code):
    """先按日期求日均值，避免频繁测量的某一天主导周均值。"""
    today = now().date()
    dates = [(today - timedelta(days=i)).isoformat() for i in reversed(range(14))]
    groups = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if row["code"] == code and row["date"] in dates:
            groups[row["unit"]][row["date"]].append(Decimal(row["value"]))
    series = []
    for unit, by_day in sorted(groups.items()):
        values = [sum(by_day[d]) / len(by_day[d]) if d in by_day else None for d in dates]
        weeks = []
        for block in (values[:7], values[7:]):
            valid = [n for n in block if n is not None]
            weeks.append(dict(count=len(valid), average=float(round(sum(valid)/len(valid), 2)) if valid else None))
        series.append(dict(unit=unit, previous=weeks[0], recent=weeks[1],
                           values=[float(round(n, 2)) if n is not None else None for n in values]))
    return dict(name=CATALOG[code][0], dates=dates, series=series)
