"""从 NLM 的年度 MeSH 描述词表构建本机英文医学主题白名单。"""

import gzip
import hashlib
import io
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import requests

URL = "https://nlmpubs.nlm.nih.gov/projects/mesh/2026/xmlmesh/desc2026.gz"
DIGEST = "449792ed59ba4d60035e44724352f7361ec0dc945b67dcd821a50ff32f81bcdb"
CACHE = Path(os.getenv("HEALTH_MODEL_CACHE", Path.home() / ".cache" / "home-health-qa")) / "mesh-2026.txt"
# 对无本机词表的安装提供基础主题，亦补充常见研究术语和英美拼写。
CORE = frozenset("""
hair graying greying genetics genetic hereditary premature canities pigmentation melanin follicle follicles
melanocyte melanocytes stem cell cells irf4 bloating gas pathophysiology mechanism mechanisms pathogenesis risk factors association
causes effects prevention review systematic meta-analysis trial cohort human adults children
sleep insomnia caffeine coffee duration quality deprivation circadian rhythm fatigue stress exercise
activity physical training sedentary walking diet dietary nutrition protein fiber sodium salt sugar
blood pressure monitoring measurement hypertension diabetes glucose hba1c hemoglobin iron deficiency
anemia anaemia kidney renal function disease gout uric acid hyperuricemia seafood purines cholesterol
vitamin calcium vitamin-d bone metabolism migraine headache pain fever cough common cold respiratory
allergy allergies asthma acne skin eczema obesity weight loss cardiovascular heart liver depression
anxiety memory cancer thyroid hormones inflammation infection immunity gut microbiome hydration
smoking alcohol pregnancy aging ageing myopia outdoor outdoors dry eye tinnitus hearing hair sunlight sunscreen
lactose intolerance dairy milk digestion lactase melatonin light blue screen time shift work
""".split())
WORD = re.compile(r"[a-z][a-z0-9-]{1,32}")
SAFE = {"a", "b", "c", "d", "e", "f", "g"}


def extract(data):
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("MeSH 年度文件校验未通过")
    words = set()
    for _, record in ET.iterparse(io.BytesIO(data)):
        if record.tag != "DescriptorRecord":
            continue
        if any((t.text or "")[:1].lower() in SAFE for t in record.findall("TreeNumberList/TreeNumber")):
            for field in record.findall(".//Term/String"):
                text = (field.text or "").lower()
                if WORD.fullmatch(text):
                    words.add(text)
                elif re.fullmatch(r"[a-z-]+(?:[ ,]+[a-z-]+){1,4}", text):
                    words.update(w for w in re.split("[ ,]+", text) if len(w) >= 4 and WORD.fullmatch(w))
        record.clear()
    return words - {"and", "or", "not", "with", "from", "into", "this", "that", "about", "without"}


@lru_cache(maxsize=1)
def vocabulary():
    if CACHE.is_file():
        return CORE.union(w for w in CACHE.read_text("ascii").splitlines() if WORD.fullmatch(w))
    return CORE


def build():
    with requests.get(URL, stream=True, allow_redirects=False, timeout=(10, 60)) as response:
        if response.status_code != 200:
            raise ValueError("未能取得 NLM 年度词表")
        data = bytearray()
        for chunk in response.iter_content(512 * 1024):
            data.extend(chunk)
            if len(data) > 320_000_000:
                raise ValueError("年度词表文件过大")
    if data[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            data = stream.read(320_000_001)
    words = extract(data)
    CACHE.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=CACHE.parent) as tmp:
        target = Path(tmp) / CACHE.name
        target.write_text("\n".join(sorted(words)), "ascii")
        target.replace(CACHE)
    vocabulary.cache_clear()
    print(f"本机检索词表共 {len(vocabulary())} 个词，重启应用后生效。")


if __name__ == "__main__":
    build()
