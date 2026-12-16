"""构建本地关键词索引，可选择同时构建 FAISS 语义索引。"""
import argparse
import os
import sqlite3
import tempfile
from pathlib import Path

from rag_store import INDEX_DIR, MODEL, PUBLIC, ROOT, STORE, create_store, digest, load_docs

BATCH_SIZE = 500


def build_index(documents, model):
    import faiss
    import numpy as np
    texts = [f"问: {doc['question']} 答: {doc['answer'][:200]}" for doc in documents]
    batches = []
    for start in range(0, len(texts), BATCH_SIZE):
        batches.append(model.encode(texts[start:start+BATCH_SIZE], convert_to_numpy=True,
                                    normalize_embeddings=True, show_progress_bar=False))
    embeddings = np.vstack(batches).astype("float32")
    total, dimension = embeddings.shape
    if total < 4096:
        index = faiss.IndexFlatIP(dimension)
    else:
        nlist = min(4096, total // 40)
        index = faiss.IndexIVFFlat(faiss.IndexFlatIP(dimension), dimension, nlist, faiss.METRIC_INNER_PRODUCT)
        index.train(embeddings)
        index.nprobe = min(20, nlist)
    index.add(embeddings)
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keyword-only", action="store_true", help="只构建关键词索引，跳过模型下载")
    opts = parser.parse_args()
    inputs = [PUBLIC, ROOT.parent / "data/knowledge.json", ROOT.parent / "huatuo_data/huatuo_clean.json",
              ROOT.parent / "huatuo26m_data/huatuo26m_lite.json"]
    docs = [doc for path in inputs if path.is_file() for doc in load_docs(path)]
    print(f"共 {len(docs)} 条问答，正在建立索引。")
    INDEX_DIR.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=INDEX_DIR) as folder:
        staging = Path(folder)
        db = sqlite3.connect(staging / STORE.name)
        try:
            create_store(db, docs)
            if not opts.keyword_only:
                import faiss
                from sentence_transformers import SentenceTransformer
                index = build_index(docs, SentenceTransformer(MODEL))
                faiss.write_index(index, str(staging / "vectors.bin"))
                db.executemany("INSERT INTO metadata VALUES (?,?)",
                               [("vector", "1"), ("model", MODEL),
                                ("sha256", digest(staging / "vectors.bin"))])
                db.commit()
        finally:
            db.close()
        if not opts.keyword_only:
            os.replace(staging / "vectors.bin", INDEX_DIR / "vectors.bin")
        os.replace(staging / STORE.name, STORE)
    print("索引构建完成，请重启后端。")


if __name__ == "__main__":
    main()
