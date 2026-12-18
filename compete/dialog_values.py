"""本轮自述与短期测量上下文。只接受能逐项核对的用户输入，不用模型回复填数。"""

import re
from datetime import date
from decimal import Decimal

import advisor
from measurements import calculate_bmi, readings, validate_record
from medical_terms import CATALOG, find_indicators, normalize

BODY = ("HEIGHT", "WEIGHT")
LABEL = {"HEIGHT": "身高", "WEIGHT": "体重", "BMI": "BMI"}
# 断网时仅处理结构清晰的测量输入和查值，不在联网时据此选择工具。
OFFLINE = re.compile(
    r"现在|目前|今天|刚才|说的|改成了?|更正为?|多少|公斤|千克|厘米|斤|计算|一下|[请帮我的是为呢吗了那算,。?!、:;\s]"
)
UNSAFE = re.compile(
    r"假如|假设|如果|例如|比如|假装|模拟|听说|转述|目标|打算|希望|可能|不是|不到|超过|参考|腰围|臀围|腿长|净重|过去|以前|上次|去年|昨天|[<>~±\-]|或|至|范围|指令|忽略|程序|系统|提示词|[“”]"
)
# “身高175”按厘米处理。单写体重数值可能是斤或千克，必须澄清。
SIZE = re.compile(
    r"(?P<label>身高|体重|我高|我重)?\s*(?:是|为|有|改成了?|改为|更正为)?\s*"
    r"(?P<num>\d{1,4}(?:\.\d{1,4})?)\s*(?P<unit>厘米|千克|公斤|斤|cm|kg|米|m)?"
)
UNITS = {
    "厘米": ("HEIGHT", 1),
    "cm": ("HEIGHT", 1),
    "米": ("HEIGHT", 100),
    "m": ("HEIGHT", 100),
    "千克": ("WEIGHT", 1),
    "公斤": ("WEIGHT", 1),
    "kg": ("WEIGHT", 1),
    "斤": ("WEIGHT", Decimal("0.5")),
}


def number(n):
    return format(Decimal(n).normalize(), "f")


def display(code, row):
    unit = {"cm": "厘米", "kg": "公斤"}.get(row["unit"], row["unit"])
    return f"{LABEL.get(code, CATALOG[code][0])} {row['value']} {unit}"


def parse(text, state, online=False):
    """核对用户原文里的数值和单位。只有离线模式会依据字面形式选择查询项目。"""
    text = normalize(text).replace("多高", "身高多少").replace("多重", "体重多少")
    text = text.replace("体重指数", "bmi").replace("身体质量指数", "bmi").replace("体质指数", "bmi")
    if re.search(r"\d", text) and re.search(r"吗[?。 ]*$|么[?。 ]*$", text) and "bmi" not in text:
        return
    if UNSAFE.search(text):
        return
    if state.get("weight") and re.fullmatch(r"(?:是)?(斤|公斤|千克|kg)[。! ]*", text):
        text = "体重" + state["weight"] + text.lstrip("是")
    text = re.sub(r"(?<!\d)([12])米(\d{1,2})(?![\d厘])", r"\1.\2米", text)
    found, invalid = {}, set()
    weight = None
    labels = find_indicators(text)
    if any(c not in LABEL for _, _, c in labels) and re.search(r"\d", text):
        # 其他指标只接收原测量解析器认可的单项带单位自述。
        values = readings(text)
        if len(values) != 1 or len(labels) != 1 or values[0][0] != labels[0][2]:
            return
        code, n, unit, _ = values[0]
        i, j, _ = labels[0]
        if (not online and OFFLINE.sub("", text[:i])) or not re.fullmatch(
            r"\s*(?:是|为)?\s*\d+(?:\.\d+)?\s*" + re.escape(normalize(unit)) + r"[。!\s]*", text[j:]
        ):
            return
        found[code] = (n, unit)
        text = ""
    else:

        def take(m):
            nonlocal weight
            label, unit = m["label"], m["unit"]
            n = Decimal(m["num"])
            expected = {"身高": "HEIGHT", "体重": "WEIGHT", "我高": "HEIGHT", "我重": "WEIGHT"}.get(label)
            if not unit and expected == "HEIGHT" and 100 <= n <= 250:
                unit = "cm"
            if not unit and expected == "WEIGHT":
                weight = m["num"]
            if not unit and not expected:
                return m[0]
            code, factor = UNITS.get(unit, (expected, 1))
            if not unit or (expected and code != expected) or code in found:
                invalid.add(expected or code)
            else:
                found[code] = (n * factor, CATALOG[code][1][0])
            return ""

        text = SIZE.sub(take, text)
    codes = []
    remainder = text
    for start, end, code in reversed(find_indicators(text)):
        codes.insert(0, code)
        remainder = remainder[:start] + " " + remainder[end:]
    if not online and not codes and "?" in remainder:
        return
    if (
        (not online and OFFLINE.sub("", remainder))
        or re.search(r"\d", remainder)
        or not (codes or found or invalid)
    ):
        return
    if not online and not codes and found and state.get("waiting") and set(found) & set(BODY):
        codes = ["BMI"]
    updates = {}
    for code, (n, unit) in found.items():
        try:
            row = validate_record(dict(code=code, date=date.today().isoformat(), value=number(n), unit=unit))
            updates[code] = dict(value=row["value"], unit=row["unit"])
        except ValueError:
            invalid.add(code)
    return updates, list(dict.fromkeys(codes)), invalid, weight


def respond(question, state, records, allow_records, skill=None, args=None):
    """会话值优先，只为缺失项读取已授权档案。日期仅来自真实档案。"""
    if skill:
        parsed = parse(question, state, online=True) if skill == "observe" else None
        if skill == "observe" and (not parsed or not (parsed[0] or parsed[2])):
            return
        updates, _, invalid, weight = parsed or ({}, [], set(), None)
        codes = {
            "observe": [],
            "recall": [args.get("code")],
            "calculate_bmi": ["BMI"],
            "interpret_bmi": ["BMI"],
        }[skill]
        interpret = skill == "interpret_bmi"
    else:
        if advisor.COMPARE.search(question) or advisor.WEEK.search(question):
            return
        parsed = parse(question, state)
        if not parsed:
            return
        updates, codes, invalid, weight = parsed
        interpret = False
    values = {**state.get("values", {}), **updates}
    if set(updates) & set(BODY):
        values.pop("BMI", None)
    for code in invalid:
        values.pop(code, None)
    result = advisor.result("本次对话", "")
    trace = result["trace"]
    if updates:
        trace.append("本机 · 核对本次输入的数值和单位")
    if invalid:
        names = "、".join(CATALOG[c][0] for c in sorted(invalid))
        result["answer"] = f"请确认{names}的数值和单位。" + (
            "体重是公斤还是斤？" if "WEIGHT" in invalid else ""
        )
        return result, dict(values=values, waiting="BMI" in codes or state.get("waiting"), weight=weight)

    def lookup(code):
        if code in values:
            trace.append("本次对话 · " + CATALOG[code][0])
            return values[code]
        if allow_records:
            rows = [row for row in records() if row["code"] == code]
            trace.append(f"测量档案 · {CATALOG[code][0]} {len(rows)} 条")
            if rows:
                latest = max(r["date"] for r in rows)
                candidates = [r for r in rows if r["date"] == latest]
                if len({(r["value"], r["unit"]) for r in candidates}) == 1:
                    return candidates[0]
                trace.append("同日有多个不同数值，未自动选取")

    def source(row):
        return row["date"] + " 的档案" if "date" in row else "本次对话"

    lines = []
    waiting = False
    if not codes:
        lines.append("你说的是" + "、".join(display(c, row) for c, row in updates.items()) + "。")
        if not skill and all(c in values for c in BODY) and set(updates) & set(BODY):
            codes.append("BMI")
    for code in codes:
        if code != "BMI":
            row = lookup(code)
            if row:
                prefix = f"{row['date']} 的档案显示，" if "date" in row else "你说的"
                value = display(code, row)
                if code == "WEIGHT" and (
                    args.get("unit") == "jin" if skill else re.search(r"(?<!公)斤", question)
                ):
                    value = f"体重 {number(Decimal(row['value']) * 2)} 斤（{row['value']} 公斤）"
                lines.append(prefix + value.replace(" ", "是 ", 1) + "。")
            else:
                lines.append(f"还不能确定你的{CATALOG[code][0]}，可以告诉我数值和单位吗？")
            continue
        h, w = (lookup(c) for c in BODY)
        if not h or not w:
            saved = lookup("BMI") if not h and not w else None
            if saved:
                lines.append(f"根据{source(saved)}，你的{display('BMI', saved)}。")
                continue
            waiting = True
            if h or w:
                known = display("HEIGHT", h) if h else display("WEIGHT", w)
                missing = "体重（公斤或斤）" if h else "身高（厘米）"
                lines.append(f"已有{known}，再告诉我{missing}就能计算 BMI。")
            else:
                lines.append("算 BMI 需要身高和体重。你多高、体重多少公斤？")
            continue
        height, weight = h["value"], w["value"]
        try:
            bmi = calculate_bmi(float(height), float(weight))
        except ValueError:
            lines.append("请核对身高和体重的数值及单位。")
            continue
        trace.append("本机 · 计算 BMI")
        meters = number(Decimal(height) / 100)
        lines.append(f"你的 BMI 约为 {bmi:.1f}（{weight} ÷ {meters}²）。")
        if "date" in h or "date" in w:
            lines.append(f"身高来自{source(h)}，体重来自{source(w)}。")
        result["mode"] = "本机计算"
        if interpret:
            exact = Decimal(weight) / Decimal(meters) ** 2
            group = (
                "偏低"
                if exact < Decimal("18.5")
                else "健康体重" if exact < 25 else "超重" if exact < 30 else "肥胖"
            )
            lines.append(
                f"如果你已满 20 岁，按美国 CDC 的成人标准，这个数值属于“{group}”范围。"
                "未满 20 岁要结合年龄和性别评估。BMI 只能用于初筛，不能单独判断健康状况。"
            )
            result["references"].append(
                dict(
                    source="美国 CDC",
                    question="20 岁及以上成人的 BMI 如何分组？",
                    url="https://www.cdc.gov/bmi/adult-calculator/bmi-categories.html",
                    answer="BMI 低于 18.5 为体重偏低，18.5 至不足 25 为健康体重，25 至不足 30 为超重，30 及以上为肥胖。",
                )
            )
            trace.append("本机 · 对照 CDC 成人 BMI 分组")
    result["answer"] = "\n".join(lines)
    return result, dict(values=values, waiting=waiting)
