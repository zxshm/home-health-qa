"""只读医学资料。词项、跨语言向量分别召回，以原网页去重。"""

import json
import re
import sqlite3
from contextlib import closing
from threading import Lock

from rag_store import INDEX_DIR


def words(text):
    return list(
        dict.fromkeys(
            w
            for w in re.findall(r"[a-z][a-z0-9]+", text.lower())
            if w not in "and the of to or is what for how why with in are as on by an".split()
        )
    )[:14]


class Corpus:
    def __init__(self, model=None, path=INDEX_DIR / "corpus" / "medical.sqlite3"):
        self.index = None
        self.model = model
        self.lock = Lock()
        self.stats = dict(passages=0, available=False)
        if not path.is_file():
            return
        self.uri = path.resolve().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(self.uri, uri=True)) as db:
                stats = json.loads(db.execute("SELECT summary FROM info").fetchone()[0])
                count = stats["passages"]
                if db.execute("SELECT count(*) FROM docs").fetchone()[0] != count:
                    return
                self.stats = dict(stats, available=True, vector_ready=False)
                if model and stats["dense"]:
                    from embedding import REVISION
                    import numpy as np
                    import faiss

                    if db.execute("SELECT revision FROM encoder").fetchone()[0] != REVISION:
                        return
                    index = faiss.IndexFlatIP(384)
                    cursor = db.execute("SELECT id, vector FROM docs ORDER BY id")
                    while batch := cursor.fetchmany(512):
                        if batch[-1][0] != index.ntotal + len(batch) - 1:
                            return
                        index.add(
                            np.frombuffer(b"".join(v for _, v in batch), dtype="<f4").reshape(len(batch), 384)
                        )
                    self.index = index
                    self.stats["vector_ready"] = True
        except (ImportError, sqlite3.Error, ValueError, TypeError, RuntimeError, KeyError):
            self.stats["error"] = "请检查语料版本和索引"

    def search(self, query, limit=3):
        if not self.stats["available"] or not query.strip():
            return []
        tokens = words(query)
        with self.lock, closing(sqlite3.connect(self.uri, uri=True)) as db:
            lexical, cosine = {}, {}
            if tokens:
                match = " OR ".join('"' + w + '"' for w in tokens)
                rows = db.execute(
                    "SELECT rowid FROM search WHERE search MATCH ? ORDER BY bm25(search,6,3,1) LIMIT 64",
                    (match,),
                )
                lexical = {i: 1 / (1 + k / 10) for k, (i,) in enumerate(rows)}
            if self.index is not None:
                scores, ids = self.index.search(self.model.encode([query[:180]]), 64)
                cosine = {int(i): float(s) for i, s in zip(ids[0], scores[0]) if i >= 0}
            ranked = []
            for i in lexical.keys() | cosine.keys():
                row = json.loads(db.execute("SELECT body FROM docs WHERE id=?", (i,)).fetchone()[0])
                title = (row["question"] + " " + row["keywords"]).lower()
                body = title + " " + row["answer"].lower()
                ratio = sum(w in body for w in tokens) / max(len(tokens), 1)
                focus = sum(w in title for w in tokens) / max(len(tokens), 1)
                sim = cosine.get(i, 0)
                if sim < 0.55 and (ratio < 0.5 or i not in lexical):
                    continue
                if tokens and ratio < 0.5 and sim < 0.72:
                    continue
                score = (
                    0.3 * (row["question"].casefold() == query.strip().casefold())
                    + sim
                    + 0.28 * lexical.get(i, 0)
                    + 0.23 * focus
                    + 0.15 * ratio
                    + 0.10 * (row["source"] == "MedlinePlus")
                )
                ranked.append((score, i, row))
            selected = {}
            for _, _, row in sorted(ranked, reverse=True):
                selected.setdefault(row["url"], row)
                if len(selected) >= limit:
                    break
            return list(selected.values())
