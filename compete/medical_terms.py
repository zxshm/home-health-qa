"""医学项目字典。检索、报告编辑、单位核对和智能体共享同一套编码。"""
import re
import unicodedata


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold().replace("μ", "u").replace("−", "-")


# 允许的单位按原文保留，不在不同实验室或项目间隐式折算。
CATALOG = {
    "SLEEP": ("睡眠时长", ("小时",), ("睡眠时间长度",)),
    "HEART_RATE": ("心率", ("bpm", "次/分"), ("静息心率",)),
    "STEPS": ("每日步数", ("步",), ("步数", "行走步数")),
    "TEMP": ("体温", ("℃",), ("身体温度",)),
    "SPO2": ("血氧饱和度", ("%",), ("血氧", "指脉氧")),
    "WEIGHT": ("体重", ("kg",), ("体重",)),
    "HEIGHT": ("身高", ("cm",), ("身高",)),
    "BMI": ("体质指数", ("kg/m²",), ("身体质量指数", "体重指数")),
    "ALT": ("丙氨酸氨基转移酶", ("U/L",), ("谷丙转氨酶", "丙氨酸转氨酶", "GPT")),
    "AST": ("天门冬氨酸氨基转移酶", ("U/L",), ("谷草转氨酶", "GOT")),
    "HBA1C": ("糖化血红蛋白", ("%", "mmol/mol"), ("A1C", "糖化血红素")),
    "FPG": ("空腹血糖", ("mmol/L", "mg/dL"), ("FBG", "FBS", "空腹葡萄糖")),
    "GLU": ("葡萄糖", ("mmol/L", "mg/dL"), ("血糖",)),
    "LDL": ("低密度脂蛋白胆固醇", ("mmol/L", "mg/dL"), ("LDL-C", "低密度脂蛋白")),
    "HDL": ("高密度脂蛋白胆固醇", ("mmol/L", "mg/dL"), ("HDL-C", "高密度脂蛋白")),
    "TG": ("甘油三酯", ("mmol/L", "mg/dL"), ()),
    "TC": ("总胆固醇", ("mmol/L", "mg/dL"), ()),
    "SCR": ("肌酐", ("μmol/L", "mg/dL"), ("血清肌酐", "血肌酐", "CREA")),
    "SUA": ("尿酸", ("μmol/L", "mg/dL"), ("血尿酸", "尿酸浓度", "UA")),
    "TSH": ("促甲状腺激素", ("mIU/L", "μIU/mL"), ()),
    "CRP": ("C反应蛋白", ("mg/L", "mg/dL"), ("C-反应蛋白", "C 反应蛋白")),
    "HGB": ("血红蛋白", ("g/L", "g/dL"), ("Hb", "血红素")),
    "WBC": ("白细胞", ("10^9/L",), ("白细胞计数",)),
    "RBC": ("红细胞", ("10^12/L",), ("红细胞计数",)),
    "PLT": ("血小板", ("10^9/L",), ("血小板计数",)),
    "SBP": ("收缩压", ("mmHg",), ("高压",)),
    "ALB": ("白蛋白", ("g/L", "g/dL"), ("血清白蛋白",)),
    "TP": ("总蛋白", ("g/L", "g/dL"), ("血清总蛋白",)),
    "GGT": ("谷氨酰转肽酶", ("U/L",), ("γ-谷氨酰转肽酶","谷氨酰基转移酶","γ-GT")),
    "ALP": ("碱性磷酸酶", ("U/L",), ()),
    "TBIL": ("总胆红素", ("μmol/L","mg/dL"), ("血清总胆红素",)),
    "DBIL": ("直接胆红素", ("μmol/L","mg/dL"), ("结合胆红素",)),
    "IBIL": ("间接胆红素", ("μmol/L","mg/dL"), ("非结合胆红素",)),
    "BUN": ("尿素氮", ("mmol/L","mg/dL"), ("血尿素氮",)),
    "UREA": ("尿素", ("mmol/L","mg/dL"), ("血清尿素",)),
    "CYS_C": ("胱抑素C", ("mg/L",), ("CysC","胱抑素 C")),
    "FT3": ("游离三碘甲状腺原氨酸", ("pmol/L","pg/mL"), ("游离T3",)),
    "FT4": ("游离甲状腺素", ("pmol/L","ng/dL"), ("游离T4",)),
    "FERRITIN": ("铁蛋白", ("ng/mL","μg/L"), ("血清铁蛋白",)),
    "B12": ("维生素B12", ("pg/mL","pmol/L"), ("维生素 B12",)),
    "VITD": ("25羟维生素D", ("ng/mL","nmol/L"), ("25-羟维生素D","25(OH)D")),
    "HCT": ("红细胞压积", ("%","L/L"), ("红细胞比容",)),
    "MCV": ("平均红细胞体积", ("fL",), ("红细胞平均体积",)),
    "MCH": ("平均红细胞血红蛋白量", ("pg",), ("平均血红蛋白量",)),
    "MCHC": ("平均红细胞血红蛋白浓度", ("g/L","g/dL"), ("平均血红蛋白浓度",)),
    "NEUT": ("中性粒细胞绝对值", ("10^9/L",), ("中性粒细胞计数",)),
    "LYMPH": ("淋巴细胞绝对值", ("10^9/L",), ("淋巴细胞计数",)),
    "ESR": ("红细胞沉降率", ("mm/h",), ("血沉",)),
    "HOMOCYSTEINE": ("同型半胱氨酸", ("μmol/L",), ("HCY",)),
    "DBP": ("舒张压", ("mmHg",), ("低压",)),
}
ALIASES = {normalize(term): code for code, (label, _, aliases) in CATALOG.items()
           for term in (code, label, *aliases)}
SPELLINGS = sorted(ALIASES, key=len, reverse=True)
PATTERN = re.compile("|".join(
    (r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])") if word.isascii() else re.escape(word)
    for word in SPELLINGS))


def find_indicators(text):
    return [(m.start(), m.end(), ALIASES[m[0]]) for m in PATTERN.finditer(normalize(text))]


def unit_key(text):
    s = normalize(text).replace(" ", "").replace("×", "").replace("*", "")
    return {"千克": "kg", "公斤": "kg", "厘米": "cm", "千克/平方米": "kg/m2",
            "109/l": "10^9/l", "1012/l": "10^12/l"}.get(s, s)


def canonical_unit(code, value):
    if code not in CATALOG or not isinstance(value, str):
        raise ValueError("未知项目或单位")
    for allowed in CATALOG[code][1]:
        if unit_key(allowed) == unit_key(value):
            return allowed
    raise ValueError("单位不适用于该指标")
