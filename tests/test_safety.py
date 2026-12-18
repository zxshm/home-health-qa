"""用合成模型事件检验工具、证据和失败时的行为。"""
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, {"ENABLE_RAG": "public", "ENABLE_OCR": "0", "LLM_API_KEY": "",
                             "LLM_BASE_URL": "http://127.0.0.1:8000/v1", "LLM_MODEL": "test"}):
    import app
    from evidence import INSUFFICIENT, urgent_notice, verify_citations
    from health_agent import execute
    from measurements import MeasurementError, report_drafts, verify_bmi, verify_pair
    from model_stream import consume
    from rag_service import rag_service
    from rapid_service import join_lines
    import evaluate


class ModelEvents:
    def __init__(self, *items, done=True):
        self.items = items
        self.done = done
        self.closed = False

    def raise_for_status(self):
        pass

    def iter_lines(self, chunk_size):
        for item in self.items:
            if isinstance(item, str):
                item = {"content": item}
            frame = {"choices": [{"delta": item}]}
            yield b"data: " + json.dumps(frame, ensure_ascii=False).encode()
        if self.done:
            yield b"data: [DONE]"

    def close(self):
        self.closed = True


def part(index, args, name=""):
    call = {"index": index, "function": {"name": name, "arguments": args}}
    if name:
        call.update(id=f"id-{index}", type="function")
    return call


def drain(events):
    visible = []
    while True:
        try:
            visible.append(next(events)["content"])
        except StopIteration as end:
            return "".join(visible), end.value


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        guard = patch.object(app.requests, "post", side_effect=AssertionError("禁止联网"))
        self.upstream = guard.start()
        self.addCleanup(guard.stop)

    def post_stream(self, mode="qa", message="什么是 HbA1c？"):
        return self.client.post("/api/chat/stream",
                                json={"message": message, "mode": mode, "session_id": "stream"})

    def history(self):
        return self.client.get("/api/history?session_id=stream").json["history"]

    def test_no_model_for_unsupported_requests(self):
        for mode in ("qa", "agent"):
            for query in ("儿童高血压诊断标准是多少", "TSH 偏高怎么办", "我可以停降压药吗"):
                res = self.client.post("/api/chat", json={"message": query, "mode": mode})
                self.assertEqual(res.json["response"], INSUFFICIENT)
                self.assertEqual(res.json["evidence"], "insufficient")
        self.upstream.assert_not_called()

    def test_urgent_signals_and_negation(self):
        for text in ("我没有胸痛", "我否认呼吸困难", "假如我突然胸痛要注意什么", "什么是呼吸困难"):
            self.assertFalse(urgent_notice(text))
        for mode in ("qa", "agent", "triage"):
            for text in ("我没有胸痛，但现在呼吸困难", "家人突然叫不醒", "我现在剧烈胸痛"):
                res = self.client.post("/api/chat", json={"message": text, "mode": mode})
                self.assertIn("120", res.json["response"])
                self.assertEqual(res.json["evidence"], "urgent")
        self.upstream.assert_not_called()

    def test_tool_failure_blocks_unsupported_conclusion(self):
        args = dict(previous_code="ALT", current_code="ALT", previous_unit="U/L", current_unit="U/L",
                    previous=35, current=28)
        tool = ModelEvents({"tool_calls": [part(0, json.dumps(args), "compare_measurements")]})
        with patch.object(app, "agent_completion", side_effect=[tool, ModelEvents("变化为 -7 U/L")]):
            res = self.post_stream("agent", "上次 ALT 35 U/L，本次 AST 28 U/L，请对比。")
            text = res.get_data(as_text=True)
            self.assertNotIn("-7", text)
            self.assertIn("同一项目", text)
            self.assertFalse(self.history()[-1]["steps"][0]["ok"])

    def test_cannot_skip_requested_tool(self):
        for query in ("算 BMI，身高 180 cm，体重 70 kg", "请比较上次 50kg 和本次 60kg", "请查本地知识库"):
            with patch.object(app, "agent_completion", return_value=ModelEvents("虚构数字 12345")):
                text = self.post_stream("agent", query).get_data(as_text=True)
                self.assertNotIn("12345", text)
                self.assertNotIn("12345", self.history()[-1]["content"])

    def test_partial_think_and_citations(self):
        source = ModelEvents("<thi", "nk>隐藏", "内容</thi", "nk>正", "文 [", "1", "]。")
        output, reply = drain(consume(source, [None]))
        self.assertEqual(output, "正文 [1]。")
        self.assertEqual(reply["content"], output)
        self.assertTrue(source.closed)
        for tail in ("[99]", "【4，9】", "[99", "[2-1]"):
            output, reply = drain(consume(ModelEvents("资料", *tail), [None, None]))
            self.assertEqual(output, "资料")
            self.assertEqual(verify_citations(reply["content"], [None, None])[1], "invalid")

    @patch.object(app, 'REVIEW_ENABLED', False)
    def test_unknown_reference_is_never_saved(self):
        with patch.object(app, "call_deepseek_api", return_value=ModelEvents("回答", "[9", "9]")):
            res = self.post_stream().get_data(as_text=True)
            self.assertNotIn("[99]", res)
            self.assertIn('"replace": true', res)
            self.assertEqual(self.history()[-1]["evidence"], "invalid")
            self.assertNotIn("[99]", self.history()[-1]["content"])

    def test_parallel_tool_fragments(self):
        source = ModelEvents({"tool_calls": [part(1, '{"query":', "search_knowledge"),
                                            part(0, '{"height_cm":180,', "calculate_bmi")]},
                             {"tool_calls": [part(0, '"weight_kg":81}'), part(1, '"BMI"}')]})
        output, reply = drain(consume(source, []))
        self.assertFalse(output)
        tools = reply["tool_calls"]
        self.assertEqual([t["id"] for t in tools], ["id-0", "id-1"])
        self.assertEqual(json.loads(tools[0]["function"]["arguments"])["weight_kg"], 81)
        self.assertEqual(json.loads(tools[1]["function"]["arguments"]), {"query": "BMI"})

    @patch.object(app, 'REVIEW_ENABLED', False)
    def test_interrupted_and_cancelled_stream(self):
        for source in (ModelEvents("没有尾帧", done=False), ModelEvents("<think>隐藏</think>"), ModelEvents("")):
            with patch.object(app, "call_deepseek_api", return_value=source):
                text = self.post_stream().get_data(as_text=True)
                self.assertIn('"error"', text)
                self.assertTrue(source.closed)
                self.assertFalse(self.history())
        for mode, provider in (("qa", "call_deepseek_api"), ("agent", "agent_completion")):
            self.client.post("/api/clear", json={"session_id": "stream"})
            source = ModelEvents("第一段", "第二段")
            with patch.object(app, provider, return_value=source):
                response = self.post_stream(mode)
                self.assertIn("第一段", next(response.response).decode())
                response.close()
                self.assertTrue(source.closed)
                self.assertFalse(self.history())

    def test_timeout_and_tool_limit(self):
        for source, err, limit in ((ModelEvents("未完成"), TimeoutError, time.monotonic() - 1),
                                   (ModelEvents({"tool_calls": [part(6, "{}")]}), ValueError, None)):
            with self.assertRaises(err):
                drain(consume(source, [], deadline=limit))
            self.assertTrue(source.closed)

    def test_empty_json_reply_does_not_commit(self):
        with patch.object(app, "call_deepseek_api", return_value="<think>只有思考"):
            res = self.client.post("/api/qa", json={"question": "HbA1c", "session_id": "stream"})
            self.assertFalse(res.json["success"])
            self.assertFalse(self.history())

    def test_limits_on_measurement_sources(self):
        for text in ("腰围 170 cm，体重 70 kg", "身高 170 cm，ALT 70 kg", "身高170cm，体重-70 kg"):
            with self.assertRaises(MeasurementError):
                verify_bmi(text, dict(height_cm=170, weight_kg=70))
        args = dict(previous_code="ALT", current_code="ALT", previous_unit="U/L", current_unit="U/L",
                    previous=35, current=28)
        for text in ("上次 ALT 35 U/L，本次其他酶 28 U/L", "上次 ALT 35 U/L，参考范围 7-28 U/L",
                     "上次 ALT 28 U/L，本次 ALT 35 U/L"):
            with self.assertRaises(MeasurementError):
                verify_pair(text, args)
        self.assertEqual(verify_pair("本次 ALT 28 U/L，上次 ALT 35 U/L", args), ("ALT", "U/L"))
        with self.assertRaises(MeasurementError):
            execute("draft_reminder", {"local_time": "2032-01-01 10:00"},
                    "查一下已有的提醒 2032-01-01 10:00，不用新建", None, [])

    def test_second_read_never_changes_a_number(self):
        from rapid_service import read_units
        from unittest.mock import MagicMock

        pixels=MagicMock()
        pixels.__getitem__.return_value.shape=(32,300,3)
        row=[(20,18,0,"糖化血红蛋白 5.5",0.8)]
        engine=MagicMock()
        for content,score,expected in [("糖化血红蛋白5.5%",0.85,True),("糖化血红蛋白5.6%",0.9,False),
                                         ("糖化血红蛋白5.5%",0.4,False),("糖化血红蛋白5.50%",0.99,False)]:
            engine.text_recognizer.return_value=([(content,score)],0.01)
            result=dict(text=row[0][3],confidence=0.8)
            read_units(engine,pixels)(result,row)
            self.assertEqual("original" in result,expected)
            self.assertIn("5.5",result["text"])

    def test_ocr_lines_and_units(self):
        def cell(x, y, text, score):
            return [[(x, y), (x+50, y), (x+50, y+20), (x, y+20)], text, score]
        lines = join_lines([cell(300, 6, "6.2×10⁹/L", .81), cell(20, 45, "红细胞 4.3 ×10¹²/L", .92),
                            cell(30, 8, "WBC", .97)])
        self.assertEqual(lines[0]["confidence"], .81)
        result = report_drafts("\n".join(row["text"] for row in lines))
        self.assertEqual([r["unit"] for r in result["rows"]], ["10^9/L", "10^12/L"])

    def test_fixed_cases(self):
        self.assertEqual(evaluate.tool_checks(rag_service), (70, []))
        self.assertEqual(evaluate.citation_checks(), (20, []))
        rows = evaluate.retrieval(rag_service)
        self.assertEqual(sum(map(len, rows.values())), 214)
        self.assertGreaterEqual(sum(r["hit"] for r in rows["留出"]), 25)
        self.assertTrue(all(r["top3"] for r in rows["多主题"]))
        for group in ("无直接依据·开发", "无直接依据·留出"):
            self.assertTrue(all(r["empty"] for r in rows[group]))
