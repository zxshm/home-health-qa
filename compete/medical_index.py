"""私人助手统一的公开医学索引。个人文档及旧版外部语料不进入本索引。"""

import atexit
import json
import os

from daily import TOPICS
from evidence import expanded_query, relevant, supported
from medical_terms import normalize
from rag_service import RAGService
from rag_store import PUBLIC, keyword_hits, load_docs, merge_hits, terms


def documents():
    extra = json.loads(PUBLIC.with_name("evidence_qa.json").read_text("utf-8"))
    return [*load_docs(PUBLIC), *TOPICS, *extra]


class MedicalIndex(RAGService):
    def __init__(self, dense=True, docs=None):
        rows = documents() if docs is None else docs
        super().__init__(builtin_docs=rows)
        self.threshold = float(os.getenv("MEDICAL_MIN_COSINE", "0.40"))
        self.catalog = {d["question"]: d for d in rows}
        if dense:
            try:
                from embedding import OnnxEncoder
                from build_vector_index import build_index

                model = OnnxEncoder(download=False)
                index = build_index(rows, model, include_aliases=True)
                self.model, self.index = model, index
                self.vector_status = "内存混合检索"
            except Exception:
                self.vector_status = "本机向量组件不可用，仅使用 BM25"

        from medical_corpus import Corpus
        self.corpus = Corpus(self.model) if docs is None else None

    def search_agent(self, question, query="", top_k=4):
        local = self.search(question, top_k=top_k)
        if not self.corpus:
            return local
        try:
            extra = self.corpus.search(query or question, top_k)
        except Exception:
            return local
        base = min(2, len(local))
        return (local[:base] + extra + local[base:])[:top_k]

    def get_status(self):
        status = super().get_status()
        status.pop("max_context_length")
        status.update(top_k=4, chinese_entries=self.count,
                      chinese_characters=sum(len(r["answer"]) for r in self.catalog.values()),
                      chinese_urls=len({r.get("url") for r in self.catalog.values() if r.get("url")}))
        if self.corpus:
            status.update(corpus=self.corpus.stats, document_count=self.count+self.corpus.stats["passages"])
        return status

    def _rank(self, query, top_k):
        # 候选仅供模型阅读。是否支持回答由后续逐句核对决定。
        if not terms(query):
            return []
        text = normalize(query)
        expanded = expanded_query(query)
        sparse = keyword_hits(self.db, expanded, 24)
        dense = []
        semantic = self.index is not None
        if semantic:
            try:
                dense = self.vector_hits(query, 24)
            except Exception:
                semantic = False
                self.vector_status = "向量查询失败，本次只使用关键词"
        # 口语表述可能没有连续词项。首名需有词项印证或与次名存在明显分差。
        best = dense[0][1] if dense else 0
        runner_up = dense[1][1] if len(dense) > 1 else self.threshold
        ranked = []
        for hit in merge_hits(sparse, dense, 48):
            doc = self.catalog[hit["question"]]
            exact = text == normalize(doc["question"])
            cosine = hit.get("cosine", 0)
            title = doc["question"] + " " + doc.get("keywords", "")
            overlap = len(set(terms(text)) & set(terms(title)))
            distinct = cosine == best and (
                best >= 0.62 and best - runner_up >= 0.08 or best >= 0.50 and overlap > 0
            )
            if not exact and (
                not supported(query, hit, candidate=True) or not (distinct or relevant(text, hit))
            ):
                continue
            if semantic and not exact and not cosine:
                # 缺乏语义印证时，不能仅依靠长句中碰巧出现的一个短词。
                aliases = [normalize(w) for w in doc.get("keywords", "").split()]
                if not any(a in text and (len(a) >= 3 or len(text) <= 6 or a.isascii()) for a in aliases):
                    continue
            # 精确标题用于查原文。其余按双路排名和标题重合度选候选。
            score = hit["score"] + min(overlap, 6) * 0.004 + 0.02 * hit.get("cosine", 0)
            ranked.append((exact, score, {**hit, **doc}))
        ranked.sort(key=lambda item: item[:2], reverse=True)
        return [d for _, _, d in ranked[:top_k]]


medical_index = MedicalIndex(dense=os.getenv("MEDICAL_DENSE", "1") != "0")
atexit.register(medical_index.db.close)
