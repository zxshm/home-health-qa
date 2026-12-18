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
FAMILY = re.compile(r"妈妈|爸爸|父亲|母亲|哥哥|姐姐|儿子|女儿|弟弟|妹妹|孩子|爷爷|奶奶|丈夫|妻子")
PERSON = re.compile(r"朋友|同事|同学|室友|舍友|他(?:的|是|身高|体重)|她(?:的|是|身高|体重)|另一个人|别人|两个人")
CONDITIONS = re.compile(r"(餐后|空腹|饭后|餐前|饭前|随机)\s*(?:(\d+(?:\.\d+)?|[一二两三四五六七八九十半])\s*(个?小时|分钟))?")
DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")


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
        # 不把上一句的任务名（如“请计算 BMI。”）当作本句第一个测量值的指标。
        clause = re.split(r"[。！？;\n]", prefix)[-1]
        label = [c for i, j, c in labels if j <= match.start() and i >= match.start()-len(clause)]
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
    relatives = list(FAMILY.finditer(message))
    mixed = False
    if relatives:
        # 仅在首个数值前已指明同一位家人且没有其他归属时允许代算。
        first = VALUE.search(normalize(message))
        remainder = FAMILY.sub("", re.sub(r"(?:我|我的)(?=" + FAMILY.pattern + r")", "", message))
        mixed = (len({m[0] for m in relatives}) != 1 or (first and first.start() < relatives[0].start())
                 or re.search(r"本人|自己|我的|我(?:身高|体重|上次|本次|这次|是|有|的)|两位|分别|俩", remainder))
    if mixed or PERSON.search(message):
        raise MeasurementError("请只提供同一个人的测量数据，并标明每次的指标和单位。")


def calculate_bmi(height_cm, weight_kg):
    """调用方已确认同一个人的输入来源和单位，这里统一检查范围和计算精度。"""
    if not (30 <= height_cm <= 300 and 0.1 <= weight_kg <= 800):
        raise ValueError("请核对身高和体重")
    return round(weight_kg / (height_cm / 100) ** 2, 1)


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


def sampling_conditions(message):
    tags = set()
    numbers = dict(zip("一二两三四五六七八九十半", "1 2 2 3 4 5 6 7 8 9 10 0.5".split()))
    for kind, amount, unit in CONDITIONS.findall(normalize(message)):
        minutes = None
        if amount:
            minutes = Decimal(numbers.get(amount, amount)) * (60 if "小时" in unit else 1)
        tags.add((kind.replace("饭", "餐"), minutes))
    return tags


def dated_order(message, code, matches):
    """仅接受两个日期各自紧跟一条同项目读数，避免把其他日期当采样时间。"""
    text = normalize(message)
    # 同一任务可以同时比较两次测量值并建立未来提醒。提醒时间不属于测量日期。
    dates = [d for d in DATE.finditer(text)
             if not (re.match(r"\s+\d{2}:\d{2}", text[d.end():])
                     and re.search(r"日历|待办|闹钟|提醒", text[max(0, d.start()-12):d.end()+20]))]
    if not dates:
        return matches
    error = MeasurementError("请分别核实两次测量日期与对应数值。")
    if len(dates) != 2 or VALUE.search(text[:dates[0].start()]):
        raise error
    try:
        days = [date.fromisoformat(d[0]) for d in dates]
    except ValueError:
        raise error from None
    if days[0] == days[1] or max(days) > date.today():
        raise error
    ordered = []
    for i, (value, unit, rank) in enumerate(matches):
        section = text[dates[i].end():dates[1].start() if i == 0 else len(text)]
        local = [(n, u) for c, n, u, _ in readings(section) if c == code]
        expected = -1 if days[i] < days[1-i] else 1
        if local != [(value, unit)] or rank not in (0, expected):
            raise error
        ordered.append((value, unit, expected))
    return ordered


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
    if before != after or len(sampling_conditions(message)) > 1:
        raise MeasurementError("检测条件或单位不同，不能直接比较。")
    matches = [(n, u, rank) for code, n, u, rank in readings(message) if code == previous]
    if len(matches) != 2 or any(u != before for _, u, _ in matches):
        raise MeasurementError("请在一条消息中标明同一项目两次的数值和单位，例如上次 ALT 30 U/L，本次 ALT 32 U/L。")
    matches = dated_order(message, previous, matches)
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
    if (code == "SLEEP" and number > 24) or (code == "HEART_RATE" and not 0 < number <= 400):
        raise ValueError("请核对单日睡眠时长或心率")
    if ((code == "STEPS" and (number > 300000 or number != number.to_integral_value()))
            or (code == "SPO2" and not 0 < number <= 100)
            or (code == "TEMP" and not 20 <= number <= 50)):
        raise ValueError("请核对步数、血氧百分比或摄氏体温")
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
