"""离线回归测试。模型、病例和向量均使用测试数据。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, {"ENABLE_RAG": "public", "ENABLE_OCR": "0", "LLM_API_KEY": "",
                             "LLM_BASE_URL": "http://127.0.0.1:8000/v1", "LLM_MODEL": "test"}):
    import app
    import build_vector_index as builder
    from rag_service import RAGService, rag_service
    from rag_store import PUBLIC, load_docs, merge_hits


def call(name, tag, **args):
    return {"type": "function", "id": tag,
            "function": {"name": name, "arguments": json.dumps(args)}}


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        guard = patch.object(app.requests, "post", side_effect=AssertionError("禁止外部请求"))
        guard.start()
        self.addCleanup(guard.stop)

    def ask(self, **overrides):
        data = {"mode": "agent", "message": "虚构任务，身高180厘米，上次体重85 kg，本次81 kg，准备 2032-06-01 09:00 的提醒。"}
        return self.client.post("/api/chat", json={**data, **overrides})

    def test_multi_tool_loop_and_history(self):
        replies = [
            {"tool_calls": [call("calculate_bmi", "a", height_cm=180, weight_kg=81),
                            call("compare_measurements", "b", previous=85, current=81,
                                 previous_unit="kg", current_unit="kg", previous_code="WEIGHT", current_code="WEIGHT")]},
            {"tool_calls": [call("draft_reminder", "c", local_time="2032-06-01 09:00")]},
            {"content": "<think>内部内容</think>已生成草稿。"}]
        with patch.object(app, "agent_completion", side_effect=replies) as model:
            data = self.ask().json
            turns = model.call_args.args[0]
            results = [json.loads(m["content"]) for m in turns if m["role"] == "tool"]
            self.assertEqual(results[0]["bmi"], 25)
            self.assertEqual(results[1]["difference"], -4)
            self.assertFalse(results[2]["saved"])
            self.assertEqual(data["response"], "已生成草稿。")
            self.assertEqual(data["draft"], "2032-06-01 09:00")
            self.assertEqual(len(data["steps"]), 3)
            sid = data["session_id"]
            history = self.client.get("/api/history", query_string={"session_id": sid}).json["history"]
            self.assertEqual([h["role"] for h in history], ["user", "assistant"])
            self.assertEqual(history[-1]["steps"], data["steps"])
        with patch.object(app, "agent_completion", return_value={"content": "好的"}) as model:
            self.ask(session_id=sid, message="继续")
            self.assertEqual(set(model.call_args.args[0][-2]), {"role", "content"})
        self.client.post("/api/clear", json={"session_id": sid})
        self.assertFalse(self.client.get("/api/history", query_string={"session_id": sid}).json["history"])

    @patch.object(app, 'REVIEW_ENABLED', False)
    def test_sse_references(self):
        replies = [{"tool_calls": [call("search_knowledge", "a", query="HbA1c")]},
                   {"content": "参考 [1]"}]
        with patch.object(app, "agent_completion", side_effect=replies):
            response = self.client.post("/api/chat/stream", json={"mode": "agent", "message": "HbA1c"})
            frames = [json.loads(line[6:]) for line in response.get_data(as_text=True).splitlines() if line]
            self.assertTrue(frames[0]["step"]["ok"])
            self.assertEqual(frames[1]["content"], "参考 [1]")
            self.assertTrue(frames[-1]["done"])
            self.assertTrue(frames[-1]["references"][0]["url"].startswith("https://medlineplus.gov/"))

    def test_failures_are_safe(self):
        with patch.object(app, "agent_completion", side_effect=Exception("内部错误详情")):
            response = self.ask(session_id="test-1")
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("内部错误详情", response.json["error"])
            self.assertFalse(self.client.get("/api/history", query_string={"session_id": "test-1"}).json["history"])
        self.assertEqual(self.ask(message=123).status_code, 400)
        self.assertEqual(self.ask(session_id="bad/id").status_code, 400)

    def test_invalid_arguments(self):
        calls = [call("calculate_bmi", "a", height_cm=False, weight_kg=80),
                 call("compare_measurements", "b", previous=1, current=1000,
                      previous_unit="kg", current_unit="g", previous_code="WEIGHT", current_code="WEIGHT"),
                 call("draft_reminder", "c", local_time="2032-06-01 08:00"),
                 call("calculate_bmi", "d", height_cm=175, weight_kg=60, unexpected=True)]
        with patch.object(app, "agent_completion", side_effect=[
                {"tool_calls": calls}, {"content": "请核对。"}]):
            data = self.ask().json
            self.assertTrue(all(not s["ok"] for s in data["steps"]))
            self.assertIsNone(data["draft"])

    def test_unknown_and_disabled_tools(self):
        for name in ("not_a_tool", "search_knowledge"):
            with patch.object(app, "agent_completion", return_value={"tool_calls": [call(name, "a")]}):
                self.assertEqual(self.ask(use_rag=False).status_code, 502)

    def test_bound_tool_rounds(self):
        replies = [{"tool_calls": [call("calculate_bmi", str(i), height_cm=165, weight_kg=60)]}
                   for i in range(4)]
        with patch.object(app, "agent_completion", side_effect=replies) as model:
            self.assertEqual(self.ask().status_code, 502)
            self.assertEqual(model.call_count, 4)
            self.assertEqual(model.call_args.args[1], [])

    def test_standard_chat(self):
        with patch.object(app, "call_deepseek_api", return_value="测试答案") as model:
            data = self.ask(mode="qa", message="什么是睡眠节律").json
            self.assertIn("生物钟", data["references"][0]["question"])
            self.assertIn("生物钟", model.call_args.args[0][-1]["content"])
            data = self.ask(mode="qa", message="什么是睡眠节律", use_rag=False).json
            self.assertNotIn("references", data)
            self.assertEqual(model.call_args.args[0][-1]["content"], "什么是睡眠节律")


class RetrievalTests(unittest.TestCase):
    def test_top_hit_and_abbreviations(self):
        examples = {"睡眠节律": "生物钟", "HbA1c": "糖化血红蛋白", "ＴＳＨ": "促甲状腺激素",
                    "LDL-C 是什么": "血脂", "ALT": "谷丙转氨酶", "CBC": "血常规", "CRP": "反应蛋白",
                    "体检报告怎么看": "参考范围", "高血压的危险因素": "增加患高血压",
                    "感冒怎么办": "普通感冒", "空腹血糖": "FPG", "1型糖尿病": "1 型糖尿病"}
        for query, expected in examples.items():
            with self.subTest(query=query):
                hit = rag_service.search(query, 1)[0]
                self.assertIn(expected, hit["question"])
                self.assertTrue(hit["url"].startswith("https://"))
        self.assertEqual(rag_service.search("火星轨道周期"), [])

    def test_search_limits(self):
        client = app.app.test_client()
        for k in (0, -1, 11, 1.2, True, "5"):
            self.assertEqual(client.post("/api/rag/search", json={"query": "BMI", "top_k": k}).status_code, 400)
        self.assertEqual(client.post("/api/rag/search", json={"query": "BMI", "top_k": 1}).json["total"], 1)

    def test_fusion(self):
        a, b = list(load_docs(PUBLIC))[:2]
        results = merge_hits([(a, None), (b, None)], [(b, 0.8), (b, 0.75)], 3)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["question"], b["question"])
        self.assertEqual(results[0]["channels"], ["keyword", "vector"])

    def test_keyword_build(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "data").mkdir()
            (root / "data/knowledge.json").write_text(json.dumps([
                {"question": "示例日记", "answer": "测试资料", "url": "https://example.invalid"}]), encoding="utf8")
            store = root / "knowledge.sqlite3"
            with patch.multiple(builder, ROOT=root / "compete", STORE=store, INDEX_DIR=root), \
                    patch.object(sys, "argv", ["build_vector_index.py", "--keyword-only"]):
                builder.main()
            svc = RAGService(store)
            try:
                hit = svc.search("示例日记", 1)[0]
                self.assertEqual(hit["url"], "")
                self.assertEqual(hit["answer"], "测试资料")
            finally:
                svc.db.close()

    def test_cached_onnx_index_round_trip(self):
        try:
            import faiss
            import onnxruntime
            import tokenizers
            from embedding import model_files
            model_files(download=False)
        except (ImportError, FileNotFoundError):
            self.skipTest("未安装可选依赖或未缓存量化模型")
        with tempfile.TemporaryDirectory(prefix="测试索引") as folder:
            base = Path(folder)
            (base / "data").mkdir()
            (base / "data/knowledge.json").write_text("这是不应读取的测试文件", encoding="utf8")
            store = base / "knowledge.sqlite3"
            with patch.multiple(builder, ROOT=base / "compete", STORE=store, INDEX_DIR=base), \
                    patch.object(sys, "argv", ["build_vector_index.py", "--onnx", "--public-only"]), \
                    patch.object(app.requests, "get", side_effect=AssertionError("测试禁止下载")):
                builder.main()
            svc = RAGService(store)
            try:
                self.assertEqual(svc.get_status()["index_type"], "BM25 + FAISS")
                hit = svc.search("糖化血红蛋白的意义", 1)[0]
                self.assertIn("糖化血红蛋白", hit["question"])
                self.assertEqual(hit["channels"], ["keyword", "vector"])
            finally:
                svc.db.close()
            (base / "vectors.bin").write_bytes(b"mismatch")
            svc = RAGService(store)
            try:
                self.assertEqual(svc.get_status()["index_type"], "BM25")
                self.assertEqual(svc.search("HbA1c")[0]["channels"], ["keyword"])
            finally:
                svc.db.close()

    def test_faiss_with_synthetic_embedding(self):
        try:
            import faiss
            import numpy as np
        except ImportError:
            self.skipTest("未安装可选向量依赖")
        svc = RAGService(public_only=True)
        self.addCleanup(svc.db.close)
        docs = list(load_docs(PUBLIC))[:2]
        encoder = Mock()
        encoder.encode.return_value = np.eye(2, dtype="float32")
        svc.index = builder.build_index(docs, encoder)
        self.assertIsInstance(svc.index, faiss.IndexFlatIP)
        svc.model = encoder
        svc.documents = docs
        encoder.encode.return_value = np.array([[1, 0]], dtype="float32")
        hits = svc.search("高血压", 3)
        self.assertEqual(hits[0]["channels"], ["keyword", "vector"])
        self.assertEqual(len([h for h in hits if "vector" in h["channels"]]), 1)


if __name__ == "__main__":
    unittest.main()
