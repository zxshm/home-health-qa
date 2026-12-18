"""只检查项目收录的公开来源。不读取档案，不发送用户问题或用药清单。"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1] / "compete" / "knowledge"


def page(card):
    u = urlsplit(card["url"])
    if u.scheme != "https" or u.hostname != "www.nhs.uk":
        raise ValueError("来源域名不在允许列表")
    res = requests.get(card["url"], timeout=15)
    res.raise_for_status()
    if urlsplit(res.url).hostname != "www.nhs.uk" or "<h1" not in res.text:
        raise ValueError(card["question"])
    return 1


def label(rows):
    first = rows[0]
    if not re.fullmatch(r"[a-f0-9-]{36}", first["id"]):
        raise ValueError("编号错误")
    res = requests.get(
        "https://api.fda.gov/drug/label.json",
        params={"search": f'set_id:"{first["id"]}"', "limit": 1},
        timeout=20,
    )
    res.raise_for_status()
    doc = res.json()["results"][0]
    if doc["set_id"] != first["id"] or first["drug"] not in str(doc["openfda"]["generic_name"]).lower():
        raise ValueError("说明书或活性成分不符")
    text = " ".join(doc["drug_interactions"]).lower()
    for rule in rows:
        if doc["effective_time"] != rule["version"]:
            raise ValueError("说明书版本变更，需重新审阅 " + rule["drug"])
        for ingredient in rule["pairs"]:
            token = ingredient
            if ingredient in {"ibuprofen", "naproxen"} and rule["drug"] in {
                "naproxen",
                "sertraline",
                "clopidogrel",
            }:
                token = "nsaid"
            if ingredient.startswith("isosorbide") or ingredient == "nitroglycerin":
                token = "nitrate"
            if token not in text:
                raise ValueError(f"请复核 {rule['drug']} 与 {ingredient} 的来源")
    return sum(len(r["pairs"]) for r in rows)


if __name__ == "__main__":
    cards = json.loads((ROOT / "primary_care.json").read_text(encoding="utf8"))
    rules = json.loads((ROOT / "drug_labels.json").read_text(encoding="utf8"))["rules"]
    by_id = {}
    for rule in rules:
        by_id.setdefault(rule["id"], []).append(rule)
    with ThreadPoolExecutor(4) as pool:
        print(
            "核对 FDA 标签版本及相互作用章节中的成分或药物类别",
            len(by_id),
            "份，共",
            sum(pool.map(label, by_id.values())),
            "个药对",
        )
        print("NHS 页面可访问", sum(pool.map(page, cards)), "篇")
    print("以上仅检查来源与覆盖范围，不能代替临床药师审阅。")
