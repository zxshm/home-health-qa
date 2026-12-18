"""本地药品说明书索引。只提示来源明确的药对，不判定个人是否能用药。"""

import json
from itertools import combinations
from pathlib import Path
import re
import unicodedata

DATA = json.loads((Path(__file__).parent / "knowledge" / "drug_labels.json").read_text(encoding="utf8"))
NAMES = DATA["ingredients"]
ALIASES = {alias: key for key, names in NAMES.items() for alias in names + [key.replace("_", " ")]}
PATTERN = "|".join(
    r"(?<![a-z])" + re.escape(s) + r"(?![a-z])" if s.isascii() else re.escape(s)
    for s in sorted(ALIASES, key=len, reverse=True)
)
DRUG = re.compile(PATTERN, re.I)
INDEX = {frozenset((r["drug"], other)): r for r in DATA["rules"] for other in r["pairs"]}


def identify(text):
    """最长名优先，避免把单硝酸异山梨酯重复识别为两种药。"""
    names = set()
    for clause in re.split(r"[,。；;\n]|但是|不过", unicodedata.normalize("NFKC", text).lower()):
        if re.search(
            "没在|不再|未服|没吃|没用过|未用|没服|已停|停用|从不|已经停|以前吃|曾经|过敏史|过敏|外用|滴眼|软膏|凝胶",
            clause,
        ):
            continue
        for match in DRUG.finditer(clause):
            names.add(ALIASES[match[0]])
    return names


def check(question, items):
    direct = identify(question)
    recorded = set()
    for n in items:
        if n["kind"] == "drug":
            recorded.update(identify(n["text"]))
    names = direct | recorded
    refs = []
    for a, b in combinations(sorted(names), 2):
        rule = INDEX.get(frozenset((a, b)))
        if not rule:
            continue
        pair = NAMES[a][0] + " + " + NAMES[b][0]
        refs.append(
            dict(
                question=pair,
                answer=rule["warning"],
                source="美国 FDA 药品标签 · " + NAMES[rule["drug"]][0] + " · " + rule["version"],
                url="https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=" + rule["id"],
            )
        )
    lines = []
    if refs:
        lines.append("有需要优先核对的组合。若正在合用，请尽快联系医生或药师。")
        lines.extend(f"• {r['question']}　{r['answer']}" for r in refs[:8])
        if len(refs) > 8:
            lines.append("其余命中请展开参考资料。")
    if recorded:
        lines.append(
            "在用药记录中识别到"
            + "、".join(NAMES[d][0] for d in sorted(recorded))
            + "，请确认现在是否仍在使用。"
        )
    if direct:
        lines.append("本次提及的成分候选为" + "、".join(NAMES[d][0] for d in sorted(direct)) + "。")
    if not refs:
        lines.append("有限索引未命中药对，不能排除相互作用。请核对完整通用名、剂型和所有在用药。")
    lines.append(
        f"仅覆盖 {len(NAMES)} 种成分中的 {len(INDEX)} 个药对。商品名、复方成分及实际用法需另行核实，不能据此自行用药或停药。"
    )
    return "\n".join(lines), refs
