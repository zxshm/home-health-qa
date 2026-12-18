"""个人资料按档案加密，检索时临时分段，不把原文或索引写入公共知识库。"""

import json
import re
import secrets
import sqlite3
from contextlib import closing
from flask import g
from profiles import database, _seal, _open
from rag_store import create_store, terms
from medical_terms import find_indicators


def documents(db):
    uid = g.client.account
    for did, blob in db.execute("SELECT did,value FROM library WHERE uid=?", (uid,)):
        yield dict(json.loads(_open(g.client.key, blob, uid + b":library:" + did.encode())), id=did)


def change(db, body):
    uid = g.client.account
    if body.get("action") == "delete" and isinstance(body.get("id"), str):
        did = body["id"]
        row = db.execute("SELECT value FROM library WHERE uid=? AND did=?", (uid, did)).fetchone()
        if row:
            data = json.loads(_open(g.client.key, row[0], uid + b":library:" + did.encode()))
            for rid in data.get("records", []):
                stored = db.execute("SELECT value FROM records WHERE uid=? AND rid=?", (uid, rid)).fetchone()
                if (
                    stored
                    and json.loads(_open(g.client.key, stored[0], uid + rid.encode())).get("report_id") == did
                ):
                    db.execute("DELETE FROM records WHERE uid=? AND rid=?", (uid, rid))
            db.execute("DELETE FROM originals WHERE uid=? AND did=?", (uid, did))
        if db.execute("DELETE FROM library WHERE uid=? AND did=?", (uid, body["id"])).rowcount != 1:
            raise ValueError("资料不存在。")
        return
    title, pages = body.get("title"), body.get("pages")
    if (
        not isinstance(title, str)
        or not 1 <= len(title.strip()) <= 60
        or not isinstance(pages, list)
        or not 1 <= len(pages) <= 80
    ):
        raise ValueError("请填写标题，资料最多 80 页。")
    if (
        not all(isinstance(p, str) for p in pages)
        or not any(p.strip() for p in pages)
        or sum(map(len, pages)) > 100000
    ):
        raise ValueError("资料为空或超出十万字。")
    if re.search(
        r"身份证|姓名[:：]|联系电话|手机号[:：]|病历号|住院号|证件号|(?<!\d)1[3-9]\d{9}(?!\d)",
        "\n".join([title, *pages]),
    ):
        raise ValueError("请先移除姓名、电话或编号等身份信息。")
    if db.execute("SELECT count(*) FROM library WHERE uid=?", (uid,)).fetchone()[0] >= 30:
        raise ValueError("个人资料已达 30 份。")
    did = secrets.token_urlsafe(12)
    data = json.dumps(dict(title=title.strip(), pages=[p.strip() for p in pages]), ensure_ascii=False)
    db.execute(
        "INSERT INTO library VALUES(?,?,?)",
        (uid, did, _seal(g.client.key, data.encode(), uid + b":library:" + did.encode())),
    )


def preview(file):
    raw = file.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("文件请控制在 8 MB 内。")
    if raw.startswith(b"%PDF-"):
        import fitz

        with fitz.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass or len(doc) > 80:
                raise ValueError("仅支持未加密且不超过 80 页的 PDF。")
            pages = []
            total = 0
            for page in doc:
                text = page.get_text()
                total += len(text)
                if total > 100000:
                    raise ValueError("资料超过十万字。")
                pages.append(text)
            if not any(x.strip() for x in pages):
                raise ValueError("没有找到文字层。")
            return pages
    return [raw.decode("utf-8-sig")]


def search(query):
    with database() as db:
        docs = list(documents(db))

    def chunks():
        for d in docs:
            for page, text in enumerate(d["pages"], 1):
                for i in range(0, len(text), 320):
                    part = text[i : i + 400]
                    yield dict(
                        question=d["title"],
                        source=f"个人资料 · 第 {page} 页 · 第 {1+i//320} 段",
                        answer=part,
                        url="",
                        keywords=" ".join(c for _, _, c in find_indicators(part)),
                    )

    keys = terms(query)
    keys.extend(c.lower() for _, _, c in find_indicators(query))
    if not keys:
        return []
    with closing(sqlite3.connect(":memory:")) as index:
        create_store(index, chunks())
        expr = " OR ".join(f'"{k}"' for k in keys[:32])
        rows = index.execute(
            "SELECT body FROM documents WHERE id IN (SELECT rowid FROM search WHERE search MATCH ? ORDER BY bm25(search,2.0,1.0) LIMIT 12)",
            (expr,),
        )
        hits = [json.loads(row[0]) for row in rows]

    def score(hit):
        body = hit["answer"].casefold()
        return (
            query.casefold() in body,
            len(set(keys) & set(terms(body + " " + hit["keywords"]))),
            len(set(keys) & set(terms(hit["question"]))),
        )

    return sorted(hits, key=score, reverse=True)[:3]
