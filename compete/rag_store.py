"""可离线使用的中文问答库。SQLite 行号与向量序号一一对应。"""
import hashlib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INDEX_DIR = ROOT / "rag_index"
STORE = INDEX_DIR / "knowledge.sqlite3"
PUBLIC = ROOT / "knowledge" / "public_qa.json"
MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
STOP = set("什么 么是 是什 如何 哪些 怎么 可以 需要 健康 知识 识库 检索 查询 本地 请问 帮我 一下 一些 应该 为什 么意 意思 是否 这个 多少 解释 介绍 相关 提供 问题 质量 知道 怎样 哪种 有哪 怎么 为何 主要 有关 关系 指标 功能 测量 重要 有什 报告 结果 看看 方法 有何 有哪 何种 原因 区别 危险 因素 可能 引起 哪个 多少 症状".split())


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def terms(text):
    """英文缩写保留为整词，中文采用相邻双字切分，兼容全角输入。"""
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"([12])\s*型糖尿病", lambda m: ("一" if m[1] == "1" else "二") + "型糖尿病", text)
    result = []
    for token in re.findall(r"[a-z][a-z0-9]*|[\u3400-\u9fff]+", text):
        if token.isascii():
            if len(token) > 1:
                result.append(token)
        else:
            result.extend(token[i:i+2] for i in range(len(token)-1) if token[i:i+2] not in STOP)
    return list(dict.fromkeys(result))


def load_docs(path):
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("语料顶层应为 JSON 数组")
    for row in rows:
        question = row["question"].strip()
        answer = row["answer"].strip()
        if question and answer:
            # 只给内置公开资料提供可点击链接，忽略外部语料中的网址字段。
            yield {"question": question, "answer": answer,
                   "keywords": row.get("keywords", "")[:300],
                   "source": row.get("source", "本地问答")[:60],
                   "url": row["url"] if path == PUBLIC else ""}


def create_store(db, docs):
    db.execute("CREATE TABLE documents (id INTEGER PRIMARY KEY, body TEXT)")
    db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
    db.execute("CREATE VIRTUAL TABLE search USING fts5(title, body, content='')")
    for i, doc in enumerate(docs):
        title = doc["question"] + " " + doc.get("keywords", "")
        db.execute("INSERT INTO documents VALUES (?, ?)", (i, json.dumps(doc, ensure_ascii=False)))
        db.execute("INSERT INTO search(rowid,title,body) VALUES (?,?,?)",
                   (i, " ".join(terms(title)), " ".join(terms(doc["answer"][:600]))))
    db.commit()


def get_doc(db, i):
    row = db.execute("SELECT body FROM documents WHERE id=?", (i,)).fetchone()
    return json.loads(row[0]) if row else None


def keyword_hits(db, query, limit):
    tokens = terms(query)[:48]
    if not tokens:
        return []
    expr = " OR ".join(f'"{token}"' for token in tokens)
    rows = db.execute("SELECT rowid FROM search WHERE search MATCH ? "
                      "ORDER BY bm25(search, 5.0, 1.0) LIMIT ?", (expr, limit))
    hits = []
    for (i,) in rows:
        doc = get_doc(db, i)
        # 要求至少命中标题或别名，或在正文中匹配多个独立词项。
        title = set(terms(doc["question"] + " " + doc.get("keywords", "")))
        if "一型" in tokens and "二型" in title and "一型" not in title:
            continue
        if title.intersection(tokens) or len(set(terms(doc["answer"][:600])).intersection(tokens)) >= 2:
            hits.append((doc, None))
    return hits


def merge_hits(keyword, vector, top_k):
    """按两路排名倒数融合，避免直接比较 BM25 与余弦相似度的量纲。"""
    pool = {}
    for channel, hits in (("keyword", keyword), ("vector", vector)):
        seen = set()
        for rank, (doc, cosine) in enumerate(hits, 1):
            key = re.sub(r"[\W_]+", "", doc["question"]).casefold()
            if not key or key in seen:
                continue
            seen.add(key)
            item = pool.setdefault(key, {"question": doc["question"][:160], "answer": doc["answer"][:400],
                                         "source": doc.get("source", "本地问答")[:60],
                                         "url": doc.get("url", ""), "channels": [], "score": 0.0})
            item["score"] += 1 / (60 + rank)
            item["channels"].append(channel)
            if cosine is not None:
                item["cosine"] = cosine
    return sorted(pool.values(), key=lambda item: item["score"], reverse=True)[:top_k]
