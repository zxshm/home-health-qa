"""用虚构材料离线核对回答发布、原文绑定、流式取消和工具边界。"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "compete"))
with patch.dict(os.environ, {"ENABLE_RAG": "public", "ENABLE_OCR": "0", "LLM_API_KEY": "",
                             "LLM_BASE_URL": "http://127.0.0.1:8000/v1", "LLM_MODEL": "test"}):
    import app
    import answer_review as review
    from evidence import INSUFFICIENT, as_reference, subqueries
    from health_agent import execute
    from measurements import MeasurementError, verify_bmi, verify_pair
    from rag_store import PUBLIC, load_docs
    from test_safety import ModelEvents


def verdict(*items, coverage="full"):
    return json.dumps(dict(coverage=coverage, items=items))


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.docs = [as_reference(d) for d in load_docs(PUBLIC)]
        self.client = app.app.test_client()
        self.enterContext(patch.object(app, "REVIEW_ENABLED", True))
        self.network = self.enterContext(patch.object(app.requests, "post", side_effect=AssertionError("禁止联网")))

    def tearDown(self):
        self.network.assert_not_called()

    def test_excerpt_no_generation(self):
        with patch.object(app, "call_deepseek_api", side_effect=AssertionError) as model:
            for ref in self.docs:
                result = self.client.post("/api/qa", json={"question": ref["question"]}).json
                self.assertEqual(result["evidence"], "excerpt")
                self.assertEqual(result["references"], [ref])
                self.assertEqual(result["response"], ref["answer"] + " [1]")
            model.assert_not_called()

    def test_first_turn_statement_without_draft(self):
        for relation in ("S", "C", "U"):
            raw = json.dumps({"relation": relation, "source": 0 if relation == "U" else 1})
            with patch.object(app, "review_completion", return_value=raw) as check, \
                    patch.object(app, "call_deepseek_api", side_effect=AssertionError) as draft:
                res = self.client.post("/api/qa", json={"question": "糖化血红蛋白只反映采血当时的血糖。"}).json
                self.assertEqual(res["review"]["relation"], relation)
                self.assertEqual(res["evidence"], "insufficient" if relation == "U" else "comparison")
                if relation != "U":
                    self.assertEqual(res["response"], self.docs[11]["answer"] + " [1]")
                check.assert_called_once()
                draft.assert_not_called()
        for text in ("怎样理解血压？", "请解释血脂。", "我今天血压高。", "糖化血红蛋白是不是血糖"):
            self.assertFalse(review.is_statement(text), text)

    def test_question_order_and_missing_evidence(self):
        query = "肌酐是怎样产生的？另外，血常规可查出什么？"
        refs = [self.docs[13], self.docs[17]]
        parts = review.separate_questions(query)
        self.assertEqual(len(parts), 2)
        for ids, status in (([2, 1], "reviewed"), ([2, 0], "partial"), ([0, 0], "insufficient"),
                            ([1], "review_failed"), ([1, 9], "review_failed"), ([True, 2], "review_failed")):
            text, state, info = review.answer_parts(parts, refs, lambda *_: json.dumps({"sources": ids}))
            self.assertEqual(state, status)
            if status == "partial":
                self.assertIn(self.docs[17]["answer"], text)
                self.assertNotIn(self.docs[13]["answer"], text)
                self.assertIn("第 2 问", text)
            if status == "reviewed":
                self.assertLess(text.index("[2]"), text.index("[1]"))
                self.assertEqual(info["parts"], ids)
        with patch.object(app, "review_completion", return_value='{"sources":[0,0]}') as model:
            resp = self.client.post("/api/chat/stream", json=dict(message=query)).get_data(as_text=True)
        self.assertIn('"insufficient"', resp)
        self.assertEqual(model.call_count, 1)

    def test_statement_stream_and_bad_source(self):
        with patch.object(app, "review_completion", return_value='{"relation":"C","source":99}'):
            text = self.client.post("/api/chat/stream", json=dict(
                mode="qa", message="HDL 是低密度脂蛋白。", session_id="claim")).get_data(as_text=True)
            self.assertIn('"review_failed"', text)
            self.assertNotIn("HDL 是低密度脂蛋白。", text)
        result = review.compare_statement("不准确的数值 80 g", [self.docs[8]],
                                          lambda *_: '{"relation":"S","source":1}')
        self.assertEqual(result[1], "insufficient")

    def test_explicit_agent_search_never_publishes_draft(self):
        call = {"id": "a", "type": "function",
                "function": {"name": "search_knowledge", "arguments": '{"query":"HbA1c"}'}}
        with patch.object(app, "agent_completion", side_effect=[
                {"tool_calls": [call]}, ModelEvents("不应展示的原因 [1]。")]), \
                patch.object(app, "review_completion", return_value=verdict([1, "U", 0], coverage="none")):
            text = self.client.post("/api/chat/stream", json=dict(
                mode="agent", message="请查本地知识库，HbA1c 表示什么？")).get_data(as_text=True)
            self.assertNotIn("不应展示", text)
            self.assertIn('"insufficient"', text)

    def test_reject_missing_coverage_and_out_of_bound_numbers(self):
        refs = [self.docs[8]]
        for text in ("2000 克钠等于 5 毫克食盐 [1]", "5.2 克食盐 [1]", "5 克食盐 [2]"):
            parts = review.statements(text)
            self.assertEqual(review.decide(parts, refs, verdict([1, "S", 1]))[1], "insufficient")
        self.assertEqual(review.decide(["5 克食盐"], refs, verdict([1, "S", 1], coverage="none"))[1], "insufficient")
        self.assertEqual(review.statements("5.2 克。 [1] 另一句 [2]。"), ["5.2 克[1]", "另一句 [2]"])

    def test_malformed_incomplete_and_timeout(self):
        for raw in ("bad", "[]", verdict([1, "S", 1]), verdict([1, "S", 2], [2, "U", 0]),
                    verdict([1, "S", 1], [1, "C", 1]), verdict([1, "S", True], [2, "U", 0]),
                    verdict([1, "S", 1], [2, "U", 1]), verdict([1, "S", 1], [2, "?", 1])):
            result = review.review_answer("问题", "隐藏内容。另一句。", self.docs[:1], lambda *_: raw)
            self.assertEqual(result, (review.FAILED, "review_failed", {}))
        self.assertEqual(review.review_answer("问题", "隐藏内容", self.docs[:1], None, 0)[1], "review_failed")

    def test_draft_cannot_write_new_claims(self):
        raw = verdict([1, "S", 1], [2, "C", 1], [3, "U", 0], coverage="part")
        refs = [self.docs[11]]
        text, status, meta = review.decide(["模型补写的机制", "已被反驳", "无依据"], refs, raw)
        self.assertEqual(status, "partial")
        self.assertEqual(meta["sources"], [1])
        self.assertEqual(text, refs[0]["answer"] + " [1]\n\n" + review.PARTIAL)
        self.assertEqual(meta["contradicted"], 1)
        self.assertEqual(meta["unknown"], 1)

    def test_stream_no_draft_or_prior_context(self):
        for mode in ("qa", "agent"):
            provider = "call_deepseek_api" if mode == "qa" else "agent_completion"
            def send(text):
                response = self.client.post("/api/chat/stream", json=dict(
                    mode=mode, message=text, session_id="review-"+mode))
                return response.get_data(as_text=True)
            with patch.object(app, provider, side_effect=[ModelEvents("隐藏", "草稿 [1]。"),
                                                         ModelEvents("另一份草稿 [1]。")]), \
                    patch.object(app, "review_completion", return_value=verdict([1, "S", 1])) as model:
                first = send("HbA1c 表示什么？前轮代号甲")
                second = send("HbA1c 代表什么？")
            self.assertNotIn("隐藏", first)
            self.assertNotIn("另一份草稿", second)
            self.assertNotIn("前轮代号甲", str(model.call_args.args[0]))
            self.assertIn(self.docs[11]["answer"], first)
            history = self.client.get("/api/history?session_id=review-"+mode).json["history"]
            self.assertEqual(history[-1]["evidence"], "reviewed")
            self.assertEqual(history[-1]["review"]["sources"], [1])
            self.assertNotIn("草稿", str(history))

    def test_cancel_and_interruption(self):
        with patch.object(app, "call_deepseek_api") as model:
            response = self.client.post("/api/chat/stream", json=dict(message="HbA1c", session_id="cancel"))
            self.assertIn("progress", next(response.response).decode())
            response.close()
            model.assert_not_called()
        with patch.object(app, "call_deepseek_api", return_value=ModelEvents("未完成", done=False)):
            resp = self.client.post("/api/chat/stream", json=dict(message="HbA1c", session_id="cancel"))
            text = resp.get_data(as_text=True)
        self.assertNotIn("未完成", text)
        self.assertIn('"error"', text)
        self.assertFalse(self.client.get("/api/history?session_id=cancel").json["history"])

    def test_invalid_citation_does_not_call_reviewer(self):
        with patch.object(app, "call_deepseek_api", return_value=ModelEvents("不应公开", "[99]")), \
                patch.object(app, "review_completion") as check:
            resp = self.client.post("/api/chat/stream", json=dict(message="HbA1c", session_id="invalid"))
            text = resp.get_data(as_text=True)
            self.assertNotIn("不应公开", text)
            self.assertIn('"invalid"', text)
            check.assert_not_called()

    def test_failure_is_closed(self):
        with patch.object(app, "call_deepseek_api", return_value="未核实数值"), \
                patch.object(app, "review_completion", side_effect=TimeoutError("私人错误详情")):
            data = self.client.post("/api/qa", json={"question": "HbA1c", "session_id": "timeout"}).json
            self.assertEqual(data["evidence"], "review_failed")
            self.assertEqual(data["response"], review.FAILED)
            history = self.client.get("/api/history?session_id=timeout").json["history"]
            self.assertNotIn("私人错误详情", str(history))
            self.assertNotIn("未核实数值", str(history))

    def test_rag_disabled_and_no_candidates(self):
        with patch.object(app, "call_deepseek_api", return_value="关闭检索") as model:
            self.assertEqual(self.client.post("/api/qa", json=dict(question="HbA1c", use_rag=False)).json["response"],
                             "关闭检索")
            self.assertEqual(self.client.post("/api/qa", json=dict(question="孕妇能停降压药吗")).json["response"],
                             INSUFFICIENT)
            self.assertEqual(model.call_count, 1)

    def test_independent_topics_and_qualifiers(self):
        svc = app.get_rag_service()
        titles = [r["question"] for r in self.docs]
        for q, *targets in json.loads((BASE / "cases/review.json").read_text("utf8"))["combined"]:
            result = [titles.index(h["question"])+1 for h in svc.search(q)]
            if targets:
                self.assertTrue(set(targets) <= set(result), (q, result))
            else:
                self.assertFalse(result, q)
                self.assertFalse(subqueries(q))
        self.assertFalse(svc.search("贫血时糖化血红蛋白结果会偏高还是偏低？"))
        self.assertFalse(svc.search("左右臂的血压相差几毫米汞柱算大？"))
        self.assertFalse(svc.search("每天分到三餐各吃几克食盐？"))
        self.assertIn("FPG", svc.search("查空腹血糖前连白水也不能喝。")[0]["question"])

    def test_partial_question_with_repeated_verb(self):
        query = "CRP 能不能准确提示炎症位置？CRP 试剂盒要多少元？"
        with patch.object(app, "review_completion", return_value='{"sources":[1,0]}'), \
                patch.object(app, "call_deepseek_api", side_effect=AssertionError):
            data = self.client.post("/api/qa", json={"question": query}).json
        self.assertEqual(data["evidence"], "partial")
        self.assertEqual(data["review"]["parts"], [1, 0])
        self.assertIn(self.docs[20]["answer"], data["response"])
        self.assertIn("第 2 问　现有资料没有直接依据。", data["response"])

    def test_indicator_only_in_body(self):
        query = "环境对体重变化没有任何影响。"
        with patch.object(app, "review_completion", return_value='{"relation":"C","source":1}'), \
                patch.object(app, "call_deepseek_api", side_effect=AssertionError):
            data = self.client.post("/api/qa", json={"question": query}).json
        self.assertEqual(data["evidence"], "comparison")
        self.assertEqual(data["review"]["relation"], "C")
        self.assertEqual(data["response"], self.docs[4]["answer"] + " [1]")

    def test_dates_and_ownership(self):
        args = dict(previous_code="ALT", current_code="ALT", previous_unit="U/L", current_unit="U/L",
                    previous=24, current=20)
        self.assertEqual(verify_pair("2024-03-04 ALT 20 U/L，2024-02-01 ALT 24 U/L。", args), ("ALT", "U/L"))
        for bad in ("2024-03-04 ALT 24 U/L，2024-02-01 ALT 20 U/L。",
                    "2024-02-31 ALT 24 U/L，2024-03-01 ALT 20 U/L。",
                    "2024-02-01 ALT 24 U/L，2024-02-01 ALT 20 U/L。",
                    "妈妈上次 ALT 24 U/L，爸爸这次 ALT 20 U/L。"):
            with self.assertRaises(MeasurementError):
                verify_pair(bad, args)
        for message in ("本人身高176厘米，朋友体重72公斤", "室友身高176厘米，室友体重72公斤",
                        "我身高176厘米，妈妈体重72公斤"):
            with self.assertRaises(MeasurementError):
                verify_bmi(message, dict(height_cm=176, weight_kg=72))

    def test_conditions_and_reminder(self):
        args = dict(previous_code="GLU", current_code="GLU", previous_unit="mmol/L", current_unit="mmol/L",
                    previous=6, current=7)
        with self.assertRaises(MeasurementError):
            verify_pair("上次饭后半小时血糖6 mmol/L，本次餐后2小时血糖7 mmol/L", args)
        self.assertEqual(verify_pair("上次饭后1小时血糖6 mmol/L，本次餐后60分钟血糖7 mmol/L", args)[0], "GLU")
        when = "2032-02-01 10:00"
        for msg in ("撤销这个提醒", "之前的提醒", "请查看这个提醒", "取消添加提醒", "设置提醒 2032-02-01 11:00"):
            with self.assertRaises(MeasurementError):
                execute("draft_reminder", {"local_time": when}, msg + " " + when, None, [])
