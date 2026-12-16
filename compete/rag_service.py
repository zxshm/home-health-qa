"""
RAG服务模块 - 基于医疗问答知识库的检索增强生成
使用FAISS进行向量检索，sentence-transformers进行文本嵌入
"""
import os
import json
import pickle
import time
import numpy as np
from typing import List, Dict, Tuple, Optional
import threading
from collections import OrderedDict

try:
    from sentence_transformers import SentenceTransformer
    import faiss
    RAG_AVAILABLE = True
except ImportError:
    RAG_AVAILABLE = False
    print("警告: RAG依赖未安装，请运行: pip install sentence-transformers faiss-cpu")

INDEX_DIR = os.path.join(os.path.dirname(__file__), 'rag_index')

os.makedirs(INDEX_DIR, exist_ok=True)

INDEX_FILE = os.path.join(INDEX_DIR, 'faiss_index_ivf.bin')
DOCS_FILE = os.path.join(INDEX_DIR, 'documents.pkl')
META_FILE = os.path.join(INDEX_DIR, 'metadata.json')

EMBEDDING_MODEL_NAME = 'paraphrase-multilingual-MiniLM-L12-v2'

TOP_K = 3
MAX_CONTEXT_LENGTH = 1000

class QueryCache:
    def __init__(self, capacity: int = 100):
        self.cache = OrderedDict()
        self.capacity = capacity

    def get(self, key: str):
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        return None

    def put(self, key: str, value):
        if key in self.cache:
            self.cache.move_to_end(key)
        else:
            if len(self.cache) >= self.capacity:
                self.cache.popitem(last=False)
        self.cache[key] = value

class RAGService:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        self.model = None
        self.index = None
        self.documents = []
        self.metadata = {}
        self.is_ready = False

        if RAG_AVAILABLE:
            self._initialize()

        self._initialized = True

    def _initialize(self):
        print("=" * 50)
        print("🔧 初始化RAG服务...")

        if os.path.exists(INDEX_FILE) and os.path.exists(DOCS_FILE):
            print("📂 发现已有向量索引，正在加载...")
            self._load_index()
        else:
            print("📝 未找到IVF向量索引，尝试加载旧版索引...")
            old_index = os.path.join(INDEX_DIR, 'faiss_index.bin')
            if os.path.exists(old_index):
                print("   发现旧版索引，需要重建")
                print("   请运行: python build_vector_index.py")
            else:
                print("   请运行: python build_vector_index.py")

        print("=" * 50)

    def _load_index(self):
        try:
            t0 = time.time()
            print("  加载嵌入模型...")
            self.model = SentenceTransformer(EMBEDDING_MODEL_NAME)
            print(f"  模型加载耗时: {time.time()-t0:.1f}秒")

            t0 = time.time()
            print("  加载FAISS索引...")
            self.index = faiss.read_index(INDEX_FILE)
            print(f"  索引加载耗时: {time.time()-t0:.1f}秒")

            t0 = time.time()
            print("  加载文档数据...")
            with open(DOCS_FILE, 'rb') as f:
                self.documents = pickle.load(f)
            print(f"  文档加载耗时: {time.time()-t0:.1f}秒")

            t0 = time.time()
            print("  加载元数据...")
            with open(META_FILE, 'r', encoding='utf-8') as f:
                self.metadata = json.load(f)

            self.is_ready = True
            print(f"✅ RAG服务初始化完成!")
            print(f"   文档数量: {len(self.documents):,}")
            print(f"   向量维度: {self.index.d}")
            print(f"   索引类型: {self.metadata.get('index_type', 'FlatIP')}")

        except Exception as e:
            print(f"❌ 加载索引失败: {e}")
            self.is_ready = False

    def encode_query(self, query: str) -> np.ndarray:
        if not self.model:
            raise RuntimeError("嵌入模型未初始化")

        embedding = self.model.encode([query], convert_to_numpy=True, normalize_embeddings=True)
        return embedding.astype('float32')

    def search(self, query: str, top_k: int = TOP_K) -> List[Dict]:
        if not self.is_ready:
            return []

        try:
            t0 = time.time()
            query_embedding = self.encode_query(query)
            encode_time = time.time() - t0

            t0 = time.time()
            distances, indices = self.index.search(query_embedding, top_k)
            search_time = time.time() - t0

            results = []
            for i, idx in enumerate(indices[0]):
                if 0 <= idx < len(self.documents):
                    doc = self.documents[idx]
                    results.append({
                        'question': doc.get('question', ''),
                        'answer': doc.get('answer', '')[:200],
                        'source': doc.get('source', ''),
                        'score': float(distances[0][i])
                    })

            return results

        except Exception as e:
            print(f"检索失败: {e}")
            return []

    def build_context(self, query: str, top_k: int = TOP_K, max_context_length: int = MAX_CONTEXT_LENGTH) -> Tuple[str, List[Dict]]:
        results = self.search(query, top_k)

        if not results:
            return "", []

        context_parts = []
        current_length = 0

        for i, result in enumerate(results):
            qa_text = f"【参考{i+1}】\n问: {result['question']}\n答: {result['answer']}\n"

            if current_length + len(qa_text) > max_context_length:
                break

            context_parts.append(qa_text)
            current_length += len(qa_text)

        context = "\n".join(context_parts)
        return context, results

    def get_status(self) -> Dict:
        return {
            'is_ready': self.is_ready,
            'rag_available': RAG_AVAILABLE,
            'document_count': len(self.documents) if self.is_ready else 0,
            'index_exists': os.path.exists(INDEX_FILE),
            'model_name': EMBEDDING_MODEL_NAME if self.is_ready else None,
            'index_type': self.metadata.get('index_type', 'FlatIP') if self.is_ready else None,
            'top_k': TOP_K,
            'max_context_length': MAX_CONTEXT_LENGTH
        }


rag_service = RAGService()


def get_rag_service() -> RAGService:
    return rag_service


def search_knowledge_base(query: str, top_k: int = TOP_K) -> List[Dict]:
    t0 = time.time()
    results = rag_service.search(query, top_k)
    elapsed = time.time() - t0
    print(f"📊 RAG检索耗时: {elapsed*1000:.0f}ms, 返回{len(results)}条结果")
    return results


def build_rag_prompt(query: str, mode: str = 'qa', top_k: int = TOP_K) -> Tuple[str, List[Dict]]:
    t0 = time.time()
    context, sources = rag_service.build_context(query, top_k)
    search_elapsed = time.time() - t0

    if not context:
        print(f"📊 RAG未检索到相关资料 ({search_elapsed*1000:.0f}ms)")
        return query, []

    rag_prompt = f"""以下是从医学知识库中检索到的相关参考资料，请参考这些资料回答用户的问题。

【检索到的参考资料】
{context}

【用户问题】
{query}

请基于以上参考资料，结合你的医学知识，给出专业、准确的回答。"""

    print(f"📊 RAG检索+构建耗时: {search_elapsed*1000:.0f}ms")
    return rag_prompt, sources
