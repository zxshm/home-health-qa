"""构建本地关键词索引，可选择同时构建 FAISS 语义索引。"""
import argparse
import os
import sqlite3
import tempfile
from pathlib import Path

from rag_store import INDEX_DIR, MODEL, PUBLIC, ROOT, STORE, create_store, digest, load_docs

BATCH_SIZE = 500


def build_index(documents, model, *, include_aliases=False):
    import faiss
    import numpy as np
    texts = [f"问: {doc['question']} 答: {doc['answer'][:200]}" for doc in documents]
    batches = []
    for start in range(0, len(texts), BATCH_SIZE):
        batches.append(model.encode(texts[start:start+BATCH_SIZE], convert_to_numpy=True,
                                    normalize_embeddings=True, show_progress_bar=False))
    embeddings = np.vstack(batches).astype("float32")
    if include_aliases:
        # 短标题和别名更接近口语查询，保留正文向量以区分同一主题下的不同问题。
        labels = [d["question"] + " " + d.get("keywords", "") for d in documents]
        vectors = model.encode(labels, convert_to_numpy=True, normalize_embeddings=True)
        embeddings += vectors.astype("float32")
        embeddings /= np.maximum(np.linalg.norm(embeddings, axis=1, keepdims=True), 1e-9)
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
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--onnx", action="store_true", help="使用轻量多语言量化模型和 FAISS")
    modes.add_argument("--keyword-only", action="store_true", help="只构建关键词索引，跳过模型下载")
    parser.add_argument("--public-only", action="store_true", help="仅构建内置公开问答，忽略个人语料")
    opts = parser.parse_args()
    inputs = [PUBLIC]
    if not opts.public_only:
        inputs.extend([ROOT.parent / "data/knowledge.json", ROOT.parent / "huatuo_data/huatuo_clean.json",
                       ROOT.parent / "huatuo26m_data/huatuo26m_lite.json"])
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
                if opts.onnx:
                    from embedding import OnnxEncoder
                    model = OnnxEncoder(download=True)
                else:
                    from sentence_transformers import SentenceTransformer
                    model = SentenceTransformer(MODEL)
                index = build_index(docs, model)
                # 由 Python 打开文件，兼容 Windows 中文路径，并避免整份索引复制到内存。
                with (staging / "vectors.bin").open("wb") as stream:
                    faiss.write_index(index, faiss.PyCallbackIOWriter(stream.write))
                db.executemany("INSERT INTO metadata VALUES (?,?)",
                               [("vector", "1"), ("model", MODEL), ("encoder", "onnx" if opts.onnx else "native"),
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
