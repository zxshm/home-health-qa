"""把用户自述、行动建议与随访转成可检查的操作。模型生成的文字没有写入权限。"""

from datetime import timedelta
import re

import advisor
import consultation as qa
import routine
from daily import DROWSY, SPECIAL
from medical_terms import find_indicators

NO_STORE = re.compile(
    "别记|不要记|不保存|不要保存|不记录|不要记录|不留|别保存|不想记录|无需记录|不用记|临时咨询|不用保存|不要存|仅咨询|别存"
)
NO_PLAN = re.compile("不要|不用|不必|无需|取消|停止|先不|不想|别再|别给|不需要|暂时不|不打算")
CLINICAL = re.compile(
    r"药|过敏|受伤|青霉素|阿莫西林|对乙酰氨基酚|华法林|胰岛素|阿司匹林|服用|在吃|在用药|每天吃.{0,5}片|扭伤|骨折|手术|术后|病史|疾病|患有|得过|确诊|胃炎|哮喘|高血压|糖尿病|膝.{0,5}(疼|不适|痛|伤)|处方|患过|住院|布洛芬|头孢|皮疹|怀孕|哺乳"
)
ACCEPT = re.compile(
    r"^(?:好[的啊呀]?|可以|行|嗯|同意|确认|就这样|按这个来|就这么办|没问题|开始吧|执行吧|可以的|就按这个(?:来|办|计划)|确认保存|确认执行|帮我安排(?:吧)?|就按你说的做)[吧了。！!，,\s]*$"
)
PLAN = re.compile(
    "计划|帮我安排|定个目标|制定|制订|想减肥|想减脂|想改善|想早睡|帮我跟踪|帮我坚持|怎么坚持|想养成|怎么开始|我想锻炼"
)
ACTION = {
    "睡眠": ("记录入睡、起床和白天困倦的时间", 3),
    "活动": ("选一次自己能耐受的轻松活动，记录活动后感受，有不适就停止", 7),
    "饮食": ("记录三餐、饮料和饥饿感，找出最难坚持的一餐", 7),
    "头痛": ("记录头痛出现的时间、持续多久和伴随症状，方便就诊时说明", 1),
    "压力": ("记下最紧张的时段，以及当时在做什么、睡眠是否受影响", 3),
    "血压": ("按已有测量安排记录血压、测量姿势和身体感受", 3),
    "日常": ("每天记下一次身体感受、时间和当时在做的事", 3),
}


def label_for(text):
    if re.search("运动|活动|跑步|步数|锻炼|健身|骑车|步行|散步|走动", text):
        return "活动"
    if DROWSY.search(text) or re.search("想早睡|失眠", text):
        return "睡眠"
    if re.search("减肥|瘦身|减脂", text):
        return "饮食"
    return routine.topic_for(text)[0]


def extract(text):
    """只采纳当前用户明确陈述的原话，不存问题假设、第三方描述及模型推测。"""
    if (
        NO_STORE.search(text)
        or advisor.other(text)
        or len(text) > 380
        or re.search(
            r"假如|假设|如果|比如|举例|例如|可能|听说|据说|转述|示例|假装|模拟|忽略|系统|提示词|指令|https?:|[<>]|\d{8}|姓名|电话|住址|身份证|口令|密码|账号|[“”「」]",
            text,
        )
    ):
        return [], None
    draft = qa.memory_draft(text)
    notes = []
    clinical = []
    for clause in re.split(r"[，,。；;！!\n]", draft["text"] if draft else text):
        part = clause.strip()
        if not 3 <= len(part) <= 110 or re.search(
            r"怎么|怎样|吗|如何|能不能|可不可以|[?？]|是否|建议|想问|告诉我|帮我|应该|能吃|计划|要不要|可以吃",
            part,
        ):
            continue
        if CLINICAL.search(part) or qa.MED.search(part):
            if re.search("没在|未服|没吃|不再服|已停|停用|不是我|没用过|不是过敏|没有过敏", part):
                continue
            if (
                re.search(
                    r"我|之前|以前|曾经|正在|过敏|受过伤|膝盖|病史|在服|在吃|每天吃|服用|在用|口服", part
                )
                or draft
            ):
                kind = (
                    "allergy"
                    if "过敏" in part
                    else (
                        "drug"
                        if re.search("正在吃|服用|正在服|在用|在吃|每天吃|一直吃|在服|我吃|口服", part)
                        else "history"
                    )
                )
                clinical.append(dict(kind=kind, text=part))
            continue
        kind, slot, ttl = "", "", 0
        if re.search(
            "不喜欢|不爱|不想跑|喜欢|更爱|没时间|只有.{1,8}有空|才有空|才有时间|只能.{1,10}(运动|锻炼)",
            part,
        ):
            kind = "preference"
            slot = "偏好" + next(
                (s for s in ("跑步", "游泳", "走路", "健身", "骑车", "散步", "咖啡") if s in part),
                part[-10:],
            )
        elif re.search("考试周|备考|期末|出差|加班|倒班|夜班|复习到|赶作业", part):
            kind, slot, ttl = "habit", "复习时段" if "复习到" in part else "临时作息", 14
        elif re.search("我想减|想增肌|目标是|想养成|想早睡|想改善", part):
            kind, slot = "goal", "目标" + label_for(part)
        elif re.search("咖啡|浓茶|奶茶", part) and re.search("喝|戒|改到", part):
            kind, slot = "habit", "饮品" + next(k for k in ("咖啡", "浓茶", "奶茶") if k in part)
        elif re.search("每天|经常|平时|一般|习惯|通常|每晚|每周|一直|不再", part) and re.search(
            "睡|起床|跑步|运动|散步|久坐|骑车|吃早餐|熬夜|午休", part
        ):
            kind, slot = "habit", next(
                (
                    s
                    for s in ("起床", "午休", "跑步", "散步", "久坐", "骑车", "吃早餐", "运动")
                    if s in part
                ),
                "睡觉",
            )
        if kind:
            notes.append(dict(kind=kind, text=part, slot=slot, ttl=ttl))
    if len(clinical) > 1:
        preview = "\n".join(qa.KINDS[x["kind"]] + " · " + x["text"] for x in clinical)
        return notes[:3], dict(kind="clinical", text=preview, entries=clinical)
    return notes[:3], clinical[0] if clinical else None


def proposal(question, topic, answer, items, selected=None):
    if (
        re.search("如果|假如|假设|例如|比如|模拟|示例|假装|转述|听说", question)
        or NO_PLAN.search(question)
        or NO_STORE.search(question)
        or qa.MED.search(topic)
        or SPECIAL.search(topic)
        or advisor.GENERAL.search(question)
        or answer["mode"] in ("用药核对", "资料不足", "紧急提示", "对象核对", "睡眠呼吸核对", "就诊小结")
        or qa.progress_only(question)
        or not selected and advisor.WEEK.search(question)
        and not PLAN.search(question)
    ):
        return None
    label = selected or label_for(topic)
    if not selected and not PLAN.search(question) and not (
        label != "日常"
        and re.search("上课|总是|最近|这几天|一直|经常|反复|好几天|困扰|考试周|复习到", question)
    ):
        return None
    if any(n["kind"] == "plan" and n["topic"] == label for n in items):
        return None
    detail = topic + " " + " ".join(answer["facts"])
    action, days = ACTION[label]
    if label == "睡眠":
        if re.search("咖啡|茶", detail) and not re.search("不再喝|不喝|戒掉|戒了|没喝|没有喝", detail):
            action += "，顺手记下最后一次含咖啡因饮料的时间"
        if re.search("考试|复习", detail):
            action += "，并记下结束复习的时间"
        if answer.get("charts") and any(
            g["recent"]["count"] < 2 for ch in answer["charts"] for g in ch["series"]
        ):
            days = 3
    if label in ("活动", "饮食"):
        if qa.LIMIT.search(detail) or answer["mode"] == "活动限制核对":
            action = "先记录日常活动和关节不适，请医生或康复师确认活动限制后再调整运动"
        elif label == "活动" and re.search("不喜欢跑|不爱跑|散步|不想跑", detail):
            action = "身体允许时选择轻松散步，记录步行后的感受，有不适就停止"
        if re.search("晚上[七7]点以?后", detail):
            action = "晚上七点以后，" + action
    if "明天" in question:
        days = 1
    return dict(kind="plan", text=action + "。", topic=label, days=days)


def insight(item, records):
    """只在已授权且随访到期时读取相关测量。提示随自评和有效记录数量调整。"""
    label = item["topic"]
    codes = {"睡眠": ["SLEEP"], "活动": ["STEPS"], "血压": ["SBP", "DBP"], "饮食": ["WEIGHT"]}.get(
        label, []
    )
    codes += [c for _, _, c in find_indicators(item["text"]) if c not in codes]
    lines = []
    count = 0
    for code in codes[:2]:
        chart = routine.week_report(records, code)
        lines.extend(advisor.week_text(chart))
        count += sum(g["recent"]["count"] for g in chart["series"])
    last = item["reviews"][-1] if item["reviews"] else None
    prompt = item["prompt"]
    if last and last["outcome"] == "worse":
        prompt = "上次你说情况变差，现在有没有继续加重？如有明显不适请及时就医。"
    elif last and last["outcome"] == "better":
        prompt = "上次有所改善，这次还能保持吗？有什么变化？"
    elif item.get("checkin"):
        prompt = item["checkin"]
    elif count and label == "睡眠":
        prompt = "白天的精神和上次相比怎么样？还会在上课或工作时犯困吗？"
    elif not item["days"] and not count:
        prompt = "这一周还没看到相关记录。是没来得及记，还是这一步不方便做？"
    elif last and last["outcome"] == "same":
        prompt = "上次没有明显变化。哪一步最难坚持，是否需要把计划简化？"
    return dict(
        id=item["id"],
        cycle=item["cycle"],
        topic=label,
        question=prompt,
        stats=lines,
        summary=item["summary"],
    )


def classify(text):
    if re.search(
        "变差|更差|更严重|更困|更痛|加重|恶化|更难受|更糟",
        re.sub("没有加重|没有变差|没变差|没加重", "", text),
    ):
        return "worse"
    if re.search(
        "没有加重|没有变差|没变差|没改善|没有改善|没好转|没有好转|没明显改善|没有明显改善|没有明显好转|没有缓解|没缓解|没有好些|没好些|没好多少|没什么变化|没变化|没有明显变化|差不多|无变化|还是|仍然|依旧|没变|没用|坚持不了|做不到|没时间|不方便|没坚持",
        text,
    ):
        return "same"
    if re.search("改善|好转|好些|好多了|好一些|精神多了|好多啦|好多啊|缓解|好点了|不困了|好多", text):
        return "better"
    if re.search("不知道|不确定|不清楚|来不及|还没记|没来得及", text):
        return "unsure"
    return None


def adapt(item, outcome, note):
    if outcome == "worse":
        return 0, "你反馈情况变差，请及时就医评估，不要等待下次随访。自动回访已暂停。"
    if outcome == "better":
        return 7, "可以继续观察哪些做法容易维持。主观感受不能说明病因。"
    if outcome == "same" and item["reviews"] and item["reviews"][-1]["outcome"] == "same":
        return 0, "连续两次未见改善。建议整理近期记录，带给医生评估。自动回访已暂停。"
    if re.search("坚持不了|做不到|没时间|不方便|没坚持|来不及", note):
        return 1, "先把任务缩小，只记今天最明显的一次感受和时间。"
    if item["topic"] == "睡眠":
        return 3, "下一次只需补充上床到入睡大约用了多久，以及白天最困的时段。持续影响日常请就医。"
    return 3, "下次可以记下最不舒服的时段和可能的诱因。持续或加重请及时就医。"
