"""构建可离线检索的英语公开医学摘要索引。只下载固定公开来源，不接触用户档案。"""

import argparse
import hashlib
import html
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import requests
from rag_store import INDEX_DIR, digest

TOPIC_DATE = "2026-12-17"
BASE = INDEX_DIR / "corpus"
FILES = {
    "medquad.zip": (
        "https://codeload.github.com/abachaa/MedQuAD/zip/refs/heads/master",
        "45aeef400844f3551a7862c3378cc9edf72818ef09d6c1d400f227207ee5179d",
    ),
    "topics.xml": (
        "https://medlineplus.gov/xml/mplus_topics_2026-12-17.xml",
        "ab7f2d53dc63846635a99d3364081aace2197169d9276f69893000b777d7c6b0",
    ),
}


def obtain(folder, name):
    path = BASE / name
    url, expected = FILES[name]
    if not path.is_file() or digest(path) != expected:
        tmp = folder / name
        with requests.get(url, stream=True, timeout=(12, 90), allow_redirects=False) as r:
            r.raise_for_status()
            with tmp.open("wb") as f:
                for block in r.iter_content(256 * 1024):
                    f.write(block)
                    if f.tell() > 80_000_000:
                        raise ValueError("来源文件超出限制")
        if digest(tmp) != expected:
            raise ValueError("来源版本发生变化，需先复核来源和许可")
        tmp.replace(path)
    return path


def clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", s or "")).split())


def sections(text, limit=1100):
    """按完整句切分，末段太短时合并，不用滑窗重复计数。"""
    buf = ""
    for part in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
        if len(buf) >= 360 and len(buf) + len(part) >= limit:
            yield buf
            buf = ""
        buf = (buf + " " + part).strip()
        while len(buf) > 1500:
            end = buf.rfind(" ", 650, 1100)
            if end < 0:
                end = 1050
            yield buf[:end]
            buf = buf[end:].strip()
    if buf:
        yield buf


def rows(folder):
    root = ET.parse(obtain(folder, "topics.xml"))
    for topic in root.findall("health-topic"):
        if topic.get("language") == "English":
            yield (
                "MedlinePlus",
                topic.get("title"),
                topic.get("url"),
                clean(topic.findtext("full-summary")),
                " ".join(clean(a.text) for a in topic.findall("also-called")),
                TOPIC_DATE,
            )
    with ZipFile(obtain(folder, "medquad.zip")) as z:
        for name in z.namelist():
            if not name.endswith(".xml"):
                continue
            try:
                doc = ET.fromstring(z.read(name))
            except ET.ParseError:
                continue
            src = doc.get("source")
            if src not in {"GHR", "GARD", "NIDDK", "NINDS", "CancerGov", "NHLBI", "CDC"}:
                continue
            link = doc.get("url", "")
            if src == "GHR":
                link = link.replace("ghr.nlm.nih.gov/condition/", "medlineplus.gov/genetics/condition/")
            link = link.replace("http://", "https://")
            aliases = " ".join(clean(n.text) for n in doc.findall(".//Synonym"))[:300]
            for qa in doc.findall(".//QAPair"):
                answer = clean(qa.findtext("Answer"))
                if re.match(
                    r"These resources|This table lists|The following resources|Where can I find", answer, re.I
                ):
                    continue
                yield (src + " · MedQuAD", clean(qa.findtext("Question")), link, answer, aliases, "2019")


def chunks(folder):
    seen = set()
    for source, title, url, answer, aliases, version in rows(folder):
        host = urlsplit(url).hostname or ""
        if not host.endswith(".gov") or not title or len(title) > 320:
            continue
        for i, text in enumerate(sections(answer), 1):
            key = hashlib.sha256(re.sub(r"\W", "", text.lower()).encode()).digest()
            if key in seen or len(text) < 105 or len(text.split()) < 15 or "http" in text or len(text) > 1500:
                continue
            if re.search(r"(?i)@(?!\s)|clinicaltrials\.gov|contact us|www\.", text):
                continue
            seen.add(key)
            yield dict(
                source=source,
                question=title,
                answer=text,
                url=url,
                keywords=aliases,
                section=f"英文资料 · 第 {i} 段",
                kind="官方健康主题" if source == "MedlinePlus" else "历史科普问答",
                version=version,
            )


def build(folder, dense):
    docs = list(chunks(folder))
    stats = dict(
        sources=dict(Counter(d["source"] for d in docs)),
        urls=len({d["url"] for d in docs}),
        passages=len(docs),
        characters=sum(len(d["answer"]) for d in docs),
        dense=dense,
    )
    print(stats, flush=True)
    if len(docs) < 10000:
        raise ValueError("语料不完整")
    path = folder / "medical.sqlite3"
    db = sqlite3.connect(path)
    try:
        db.execute("CREATE TABLE docs(id INTEGER PRIMARY KEY, body TEXT NOT NULL, vector BLOB)")
        db.execute(
            "CREATE VIRTUAL TABLE search USING fts5(title, aliases, passage, tokenize='porter unicode61')"
        )
        db.execute("CREATE TABLE info(summary TEXT)")
        db.execute("INSERT INTO info VALUES(?)", (json.dumps(stats),))
        if dense:
            from embedding import OnnxEncoder, REVISION

            model = OnnxEncoder(download=True)
            db.execute("PRAGMA user_version = 1")
            db.execute("CREATE TABLE encoder(revision TEXT)")
            db.execute("INSERT INTO encoder VALUES(?)", (REVISION,))
        for start in range(0, len(docs), 192):
            part = docs[start : start + 192]
            vectors = (
                model.encode([d["question"] + ". " + d["answer"][:330] for d in part]) if dense else None
            )
            for i, d in enumerate(part):
                v = vectors[i].astype("<f4").tobytes() if dense else None
                db.execute(
                    "INSERT INTO docs VALUES(?,?,?)", (start + i, json.dumps(d, ensure_ascii=False), v)
                )
                db.execute(
                    "INSERT INTO search(rowid,title,aliases,passage) VALUES(?,?,?,?)",
                    (start + i, d["question"], d["keywords"], d["answer"]),
                )
            if start % 1920 == 0:
                print("已建立", min(len(docs), start + 192), "条索引", flush=True)
        db.commit()
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("索引不完整")
    finally:
        db.close()
    os.replace(path, BASE / path.name)
    print("索引已发布，请重启本机助手。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keyword-only", action="store_true")
    parser.add_argument("--topics-date", help="MedlinePlus 主题快照日期 YYYY-MM-DD")
    parser.add_argument("--topics-sha256", help="已核对的官方主题 XML 的 SHA-256")
    opts = parser.parse_args()
    if opts.topics_date or opts.topics_sha256:
        if not (
            re.fullmatch(r"20\d\d-\d\d-\d\d", opts.topics_date or "")
            and re.fullmatch(r"[a-fA-F0-9]{64}", opts.topics_sha256 or "")
        ):
            parser.error("请同时指定有效的日期和校验值")
        TOPIC_DATE = opts.topics_date
        FILES["topics.xml"] = (
            f"https://medlineplus.gov/xml/mplus_topics_{TOPIC_DATE}.xml",
            opts.topics_sha256.lower(),
        )
    BASE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BASE) as work:
        build(Path(work), not opts.keyword_only)
