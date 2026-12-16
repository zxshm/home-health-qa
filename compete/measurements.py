"""只从明确标注的测量值中提取工具依据。数字不清、项目冲突时要求复核。"""
import re
from datetime import date
from decimal import Decimal

from medical_terms import CATALOG, canonical_unit, find_indicators, normalize


class MeasurementError(ValueError):
    """固定的用户复核提示。"""


NUMBER = r"\d{1,7}(?:\.\d{1,5})?"
UNITS = sorted({re.escape(normalize(u)) for _, allowed, _ in CATALOG.values() for u in allowed}
               | {"千克", "公斤", "厘米", "米", "m", r"[×*]?\s*10\^?(?:9|12)/l"}, key=len, reverse=True)
VALUE = re.compile(r"(?:(?<![a-z0-9.+\-<>/])|(?<=->))(" + NUMBER + r")\s*(" + "|".join(UNITS) + r")(?![a-z0-9/])")
FIRST = re.compile(r"(?:上次|前次|之前|上回|上月|原来|去年|先前|前一|起初|过去|初次)")
LAST = re.compile(r"(?:这次|本次|当前|最新|今天|现在|此次|本月|今年|这回)")
ORDER = re.compile(FIRST.pattern + "|" + LAST.pattern)
TRANSITION = re.compile(r"从.+(?:到|变为|降至|升至)|→|->")
PERSON = re.compile(r"妈妈|爸爸|父亲|母亲|哥哥|姐姐|儿子|女儿|弟弟|妹妹|朋友|同事|孩子|他(?:的|是)|她(?:的|是)")
CONDITIONS = re.compile(r"餐后|空腹|饭后|餐前|饭前|随机")


def readings(message):
    """提取数值、项目、单位和顺序标记。只读发起本次操作的文本。"""
    text = normalize(message)
    labels = find_indicators(text)
    values = []
    cursor = 0
    previous_code = ""
    for match in VALUE.finditer(text):
        prefix = text[cursor:match.start()]
        cursor = match.end()
        if re.search(r"[<≤≥\-+~/>]\s*$|(?<![升降])至\s*$|参考(?:范围|区间|值)?[ :]*$|\d,\s*$", prefix.replace("->", "→")):
            previous_code = ""
            continue
        label = [c for i, j, c in labels if j <= match.start() and i >= match.start()-len(prefix)]
        num, unit = Decimal(match[1]), match[2]
        if unit in ("cm", "厘米", "m", "米"):
            code = "HEIGHT"
            if unit in ("m", "米"):
                num *= 100
            unit = "cm"
        elif unit in ("kg", "公斤", "千克"):
            code, unit = "WEIGHT", "kg"
        else:
            code = label[-1] if label else previous_code
        # 显式标签优先于单位猜测。腰围等长度不可直接作为身高，其他项目也不能当成体重。
        if ((label and label[-1] != code) or re.search("腰围|臀围|头围|腿长|臂长|直径|周长|净重|目标体重", prefix)):
            previous_code = ""
            continue
        if not label and code not in ("HEIGHT", "WEIGHT"):
            connector = ORDER.sub("", prefix)
            if not re.fullmatch(r"[\s,。;:、]*(?:是|为|从|到|变为|降至|升至|→|->)?\s*", connector):
                previous_code = ""
                continue
        try:
            unit = canonical_unit(code, unit)
        except ValueError:
            previous_code = ""
            continue
        tags = ORDER.findall(prefix)
        rank = 0 if not tags else (-1 if FIRST.fullmatch(tags[-1]) else 1)
        previous_code = code
        values.append((code, num, unit, rank))
    return values


def check_person(message):
    if PERSON.search(message):
        raise MeasurementError("请只提供同一个人的测量数据，并标明每次的指标和单位。")


def verify_bmi(message, args):
    check_person(message)
    values = readings(message)
    height = {n for c, n, _, _ in values if c == "HEIGHT"}
    weights = [(rank, n) for c, n, _, rank in values if c == "WEIGHT"]
    if not weights or height != {Decimal(str(args["height_cm"]))}:
        raise MeasurementError("请在本条消息中提供身高和体重并标明单位，例如身高 170 cm、体重 65 kg。")
    if len(weights) > 1 and len(set(n for _, n in weights)) > 1:
        current = [n for r, n in weights if r == 1]
        if not current and TRANSITION.search(message):
            current = [weights[-1][1]]
        if len(current) != 1:
            raise MeasurementError("发现多次体重，请标明本次体重。")
    else:
        current = [weights[0][1]]
    if Decimal(str(args["weight_kg"])) != current[0]:
        raise MeasurementError("无法核对本次体重，请确认数值和单位。")


def verify_pair(message, args):
    check_person(message)
    previous = args["previous_code"].upper().strip()
    current = args["current_code"].upper().strip()
    if previous != current or previous not in CATALOG:
        raise MeasurementError("两次必须是同一个医学指标，请核对项目名称。")
    try:
        before = canonical_unit(previous, args["previous_unit"])
        after = canonical_unit(current, args["current_unit"])
    except ValueError:
        raise MeasurementError("单位与指标不匹配，请核对原报告。") from None
    if before != after or len(set(CONDITIONS.findall(message))) > 1:
        raise MeasurementError("检测条件或单位不同，不能直接比较。")
    matches = [(n, u, rank) for code, n, u, rank in readings(message) if code == previous]
    if len(matches) != 2 or any(u != before for _, u, _ in matches):
        raise MeasurementError("请在一条消息中标明同一项目两次的数值和单位，例如上次 ALT 30 U/L，本次 ALT 32 U/L。")
    if matches[0][2] == matches[1][2] != 0:
        raise MeasurementError("两次记录的先后顺序不清楚，请标明上次和本次。")
    if not any(r for _, _, r in matches) and not TRANSITION.search(message):
        raise MeasurementError("请标明上次和本次，避免比较方向颠倒。")
    matches.sort(key=lambda item: item[2])
    if [n for n, _, _ in matches] != [Decimal(str(args[k])) for k in ("previous", "current")]:
        raise MeasurementError("变化量的数值或先后顺序无法核对，请重新确认。")
    return previous, before


def validate_record(row):
    if not isinstance(row, dict):
        raise ValueError("记录格式不正确")
    code = row.get("code")
    if not isinstance(code, str) or code not in CATALOG:
        raise ValueError("请选择指标")
    measured = row.get("date")
    if not isinstance(measured, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", measured):
        raise ValueError("请填写实际检测日期")
    try:
        day = date.fromisoformat(measured)
    except ValueError:
        raise ValueError("检测日期无效") from None
    if day < date(1900, 1, 1) or day > date.today():
        raise ValueError("请检查检测日期")
    value = str(row.get("value", "")).strip()
    if not re.fullmatch(NUMBER, value):
        raise ValueError("请填写非负数值，最多五位小数")
    number = Decimal(value)
    if (code == "HEIGHT" and not 30 <= number <= 300) or (code == "WEIGHT" and not 0 < number <= 800):
        raise ValueError("请核对身高或体重")
    unit = canonical_unit(code, row.get("unit"))
    reference = row.get("reference", "")
    if not isinstance(reference, str) or len(reference) > 50:
        raise ValueError("参考范围最多 50 字")
    return {"code": code, "date": measured, "value": value, "unit": unit, "reference": reference.strip()}


def report_drafts(text):
    """每行只提取一个带单位的项目。遇到范围值、错位或多项目行就留待人工录入。"""
    if not isinstance(text, str) or len(text) > 15000:
        raise ValueError("报告文本最长 15000 字")
    rows, skipped = [], []
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        normalized = normalize(line)
        labels = find_indicators(normalized)
        codes = {code for _, _, code in labels}
        numeric = VALUE.search(normalized)
        if not numeric or len(codes) != 1 or labels[-1][1] > numeric.start():
            skipped.append(line_no)
            continue
        code = labels[0][2]
        prefix = normalized[labels[-1][1]:numeric.start()]
        if re.search(r"[\d<>≤≥±./+\-]|参考|范围|上限|下限|目标|对照", prefix) or "参考" in normalized[:labels[0][0]]:
            skipped.append(line_no)
            continue
        try:
            unit = canonical_unit(code, numeric[2])
        except ValueError:
            skipped.append(line_no)
            continue
        remainder = normalized[numeric.end():]
        interval = re.search(r"(\d+(?:\.\d+)?)\s*[-~～至–]\s*(\d+(?:\.\d+)?)", remainder)
        if re.search(r"\d", remainder) and (not interval or re.search(r"\d", remainder[:interval.start()] + remainder[interval.end():])):
            skipped.append(line_no)
            continue
        rows.append({"code": code, "unit": unit, "value": numeric[1], "line": line_no,
                     "reference": interval[0] if interval else ""})
    return {"rows": rows, "skipped": skipped}
