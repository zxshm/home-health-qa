"""
构建RAG向量索引脚本（优化版）
运行此脚本将医疗问答数据转换为向量索引
使用IVF索引加速检索
"""
import os
import json
import pickle
import time
from typing import List, Dict

try:
    from sentence_transformers import SentenceTransformer
    import faiss
    import numpy as np
except ImportError:
    print("请先安装依赖: pip install sentence-transformers faiss-cpu")
    exit(1)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, 'huatuo_data')
DATA_DIR_26M = os.path.join(BASE_DIR, 'huatuo26m_data')
INDEX_DIR = os.path.join(os.path.dirname(__file__), 'rag_index')

os.makedirs(INDEX_DIR, exist_ok=True)

HUAUTO_CLEAN_PATH = os.path.join(DATA_DIR, 'huatuo_clean.json')
HUAUTO_26M_PATH = os.path.join(DATA_DIR_26M, 'huatuo26m_lite.json')

INDEX_FILE = os.path.join(INDEX_DIR, 'faiss_index_ivf.bin')
DOCS_FILE = os.path.join(INDEX_DIR, 'documents.pkl')
META_FILE = os.path.join(INDEX_DIR, 'metadata.json')

EMBEDDING_MODEL_NAME = 'paraphrase-multilingual-MiniLM-L12-v2'
BATCH_SIZE = 500
MAX_DOCS = None


def load_huatuo_clean() -> List[Dict]:
    print(f"📂 加载 huatuo_clean.json...")
    docs = []

    with open(HUAUTO_CLEAN_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)

    for item in data:
        docs.append({
            'question': item.get('question', ''),
            'answer': item.get('answer', ''),
            'source': 'huatuo_clean'
        })

    print(f"   加载了 {len(docs):,} 条数据")
    return docs


def load_huatuo26m() -> List[Dict]:
    print(f"📂 加载 huatuo26m_lite.json...")
    docs = []

    with open(HUAUTO_26M_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)

    for item in data:
        docs.append({
            'question': item.get('question', ''),
            'answer': item.get('answer', ''),
            'source': 'huatuo26m_lite',
            'label': item.get('label', ''),
            'related_diseases': item.get('related_diseases', ''),
            'score': item.get('score', 0)
        })

    print(f"   加载了 {len(docs):,} 条数据")
    return docs


def build_index(documents: List[Dict], model: SentenceTransformer):
    print(f"\n🔨 构建IVF向量索引...")

    texts = []
    for doc in documents:
        text = f"问: {doc['question']} 答: {doc['answer'][:200]}"
        texts.append(text)

    total = len(texts)
    print(f"   总文档数: {total:,}")

    all_embeddings = []
    for i in range(0, total, BATCH_SIZE):
        batch = texts[i:i+BATCH_SIZE]
        print(f"   处理进度: {min(i+BATCH_SIZE, total):,}/{total:,} ({min(i+BATCH_SIZE, total)*100/total:.1f}%)")

        embeddings = model.encode(batch, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False)
        all_embeddings.append(embeddings)

    all_embeddings = np.vstack(all_embeddings).astype('float32')

    dimension = all_embeddings.shape[1]
    # 小型自建语料采用精确检索，避免训练样本少于聚类中心。
    if total < 4096:
        index = faiss.IndexFlatIP(dimension)
    else:
        nlist = min(4096, total // 40)
        quantizer = faiss.IndexFlatIP(dimension)
        index = faiss.IndexIVFFlat(quantizer, dimension, nlist, faiss.METRIC_INNER_PRODUCT)
        index.train(all_embeddings)
        index.nprobe = min(20, nlist)
    index.add(all_embeddings)

    print(f"   索引构建完成! 向量数量: {index.ntotal:,}")
    return index


def save_index(index, documents: List[Dict], metadata: Dict):
    print(f"\n💾 保存索引文件...")

    faiss.write_index(index, INDEX_FILE)
    print(f"   ✓ FAISS索引: {INDEX_FILE}")

    with open(DOCS_FILE, 'wb') as f:
        pickle.dump(documents, f)
    print(f"   ✓ 文档数据: {DOCS_FILE} ({os.path.getsize(DOCS_FILE) / 1024 / 1024:.1f} MB)")

    with open(META_FILE, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
    print(f"   ✓ 元数据: {META_FILE}")


def main():
    print("=" * 60)
    print("🏥 医疗问答RAG向量索引构建工具（IVF优化版）")
    print("=" * 60)

    start_time = time.time()

    print(f"\n📦 加载嵌入模型: {EMBEDDING_MODEL_NAME}")
    model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    print(f"   模型加载完成! 向量维度: {model.get_sentence_embedding_dimension()}")

    all_documents = []

    if os.path.exists(HUAUTO_CLEAN_PATH):
        docs = load_huatuo_clean()
        all_documents.extend(docs)
    else:
        print(f"⚠️  文件不存在: {HUAUTO_CLEAN_PATH}")

    if os.path.exists(HUAUTO_26M_PATH):
        docs = load_huatuo26m()
        all_documents.extend(docs)
    else:
        print(f"⚠️  文件不存在: {HUAUTO_26M_PATH}")

    if not all_documents:
        print("❌ 没有加载到任何数据!")
        return

    if MAX_DOCS:
        all_documents = all_documents[:MAX_DOCS]
        print(f"\n📊 限制文档数量为: {MAX_DOCS:,}")

    print(f"\n📊 总文档数: {len(all_documents):,}")

    index = build_index(all_documents, model)

    metadata = {
        'total_documents': len(all_documents),
        'embedding_model': EMBEDDING_MODEL_NAME,
        'vector_dimension': index.d,
        'index_type': 'IVFFlat' if hasattr(index, 'nlist') else 'FlatIP',
        'nlist': getattr(index, 'nlist', None),
        'nprobe': getattr(index, 'nprobe', None),
        'sources': {
            'huatuo_clean': sum(1 for d in all_documents if d.get('source') == 'huatuo_clean'),
            'huatuo26m_lite': sum(1 for d in all_documents if d.get('source') == 'huatuo26m_lite')
        },
        'build_time': time.time() - start_time
    }

    save_index(index, all_documents, metadata)

    elapsed = time.time() - start_time
    print(f"\n✅ 构建完成!")
    print(f"   总耗时: {elapsed:.1f} 秒")
    print(f"   文档数: {len(all_documents):,}")
    print(f"   索引文件: {os.path.getsize(INDEX_FILE) / 1024 / 1024:.1f} MB")
    print("=" * 60)


if __name__ == '__main__':
    main()
