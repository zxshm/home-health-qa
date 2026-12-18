"""私人咨询回归。所有资料均为合成，模型测试只使用进程内替身。"""
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, ENABLE_RAG="public", ENABLE_OCR="0", LLM_BASE_URL=""):
    import app
    from rag_service import search_knowledge_base
    from measurements import validate_record


ROOT = "/api/personal/"
ROW = dict(code="SLEEP", date="2025-03-01", value="5", unit="小时")


class PersonalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "demo.db"
        config = patch.dict(app.app.config, TESTING=True, HEALTH_DB=str(self.path),
                            PERSONAL_MODEL=lambda: None, PERSONAL_SEARCH=lambda: search_knowledge_base)
        config.start()
        self.addCleanup(config.stop)
        self.user = dict(name=secrets.token_hex(6), password=secrets.token_hex(16))
        self.c = self.login("create")

    def login(self, action, user=None):
        client = app.app.test_client()
        res = client.post("/api/profile", json=dict(user or self.user, action=action))
        self.assertEqual(res.status_code, 200)
        client.environ_base["HTTP_X_HEALTH_VIEW"] = res.headers["X-Health-View"]
        return client

    def add(self, kind, text):
        response = self.c.post(ROOT + "memory", json=dict(kind=kind, text=text, confirmed=True))
        self.assertEqual(response.status_code, 200)
        return ROOT + "memory/" + response.json["id"]

    def ask(self, question, scope=(), sid="", **kwargs):
        return self.c.post(ROOT + "chat", json=dict(question=question, scope=scope, session_id=sid, **kwargs))

    def test_chat_first_navigation(self):
        self.add("habit", "不应嵌入页面的测试习惯")
        for route in ("/", "/personal"):
            page = self.c.get(route)
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            self.assertIn('id="composer"', html)
            self.assertIn('id="permissions" hidden', html)
            self.assertNotIn('/tools?mode=', html)
            self.assertIn('id="upload" type="file" multiple', html)
            self.assertIn('id="archive"',html)
            self.assertNotIn('id="init-panel"', html)
            self.assertNotIn("不应嵌入页面的测试习惯", html)
        self.assertEqual(self.c.get('/tools?mode=qa').location,'/personal')
        self.assertIn('id="desk"', self.c.get("/records").get_data(as_text=True))

    def test_scope_and_confirmation(self):
        self.assertEqual(self.c.post(ROOT + "memory", json=dict(kind="habit", text="咖啡")).status_code, 400)
        self.assertEqual(self.ask("困", ["wrong"]).status_code, 400)
        self.assertEqual(self.ask("困", phone=[ROW]).status_code, 400)
        self.assertEqual(self.ask("困", ["phone"], phone=[dict(ROW, value="25")]).status_code, 400)
        self.assertEqual(self.c.get(ROOT + "memory", headers={"X-Health-View":"stale"}).status_code, 409)
        self.assertEqual(app.app.test_client().get(ROOT + "memory").status_code, 403)
        self.assertEqual(self.c.get(ROOT + "memory").json["items"], [])
        with self.assertRaises(ValueError):
            validate_record(dict(ROW, code="HEART_RATE", unit="bpm", value="0"))

    def test_encryption_and_isolation(self):
        path = self.add("habit", "晚间喝双份咖啡")
        self.assertNotIn("晚间喝双份咖啡".encode(), self.path.read_bytes())
        other = self.login("create", dict(self.user, name=secrets.token_hex(6)))
        self.assertEqual(other.get(ROOT + "memory").json["items"], [])
        self.assertEqual(other.delete(path, json=dict(confirmed=True)).status_code, 404)
        self.assertEqual(self.login("unlock").get(ROOT + "memory").json["items"][0]["text"], "晚间喝双份咖啡")
        sid = self.ask("白天困", ["habit"]).json["session_id"]
        self.assertEqual(other.post(ROOT + "chat", json=dict(question="继续", scope=["habit"], session_id=sid)).status_code, 409)
        self.c.post("/api/profile", json=dict(action="lock"))
        self.assertEqual(self.c.get(ROOT + "memory").status_code, 409)

    def test_changed_or_deleted_memory(self):
        path = self.add("habit", "睡前喝咖啡")
        self.assertEqual(self.c.put(path, json=dict(kind="habit", text="夜班习惯", confirmed=True)).status_code, 200)
        first = self.ask("最近总犯困", ["habit"]).json
        self.assertIn("夜班习惯", str(first["facts"]))
        self.assertNotIn("咖啡", str(first["facts"]))
        self.assertEqual(self.ask("继续", [], first["session_id"]).status_code, 409)
        self.login("unlock").delete(path, json=dict(confirmed=True))
        self.assertEqual(self.ask("继续", ["habit"], first["session_id"]).status_code, 409)
        self.assertFalse(self.ask("白天困", ["habit"]).json["facts"])

    def test_records_and_followup(self):
        rows = [ROW, dict(ROW, date="2025-03-02", value="6"),
                dict(ROW, code="ALT", unit="U/L", value="45", reference="不应发送")]
        self.c.post("/api/records", json=dict(records=rows, confirmed=True))
        self.assertFalse(self.ask("犯困").json["facts"])
        result = self.ask("我上课特别困", ["records"]).json
        self.assertIn("5.50 小时", str(result["facts"]))
        self.assertNotIn("不应发送", str(result))
        self.assertIn("睡眠", str(result["references"]))
        second = self.ask("周末好一些", ["records"], result["session_id"]).json
        self.assertEqual(second["facts"], result["facts"])
        rid = self.c.get("/api/records").json["records"][0]["id"]
        self.c.delete("/api/records/" + rid, json=dict(confirmed=True))
        self.assertEqual(self.ask("继续", ["records"], result["session_id"]).status_code, 409)

    def test_urgent_and_medication(self):
        self.add("allergy", "曾服布洛芬起疹")
        self.add("drug", "华法林")
        self.add("history", "胃炎")
        self.add("habit", "咖啡")
        scopes = ["habit", "drug", "history", "allergy"]
        with patch("personal.memories", side_effect=AssertionError):
            urgent = self.ask("我突然胸痛", scopes).json
            self.assertIn("120", urgent["answer"])
            self.assertFalse(urgent["trace"])
            self.assertFalse(self.ask("妈妈能吃布洛芬吗", scopes).json["facts"])
        result = self.ask("头疼能吃布洛芬吗", scopes).json
        self.assertEqual(result["mode"], "用药核对")
        for word in ("华法林", "胃炎", "起疹", "药师"):
            self.assertIn(word, result["answer"])
        self.assertNotIn("咖啡", str(result))

    def test_checkin_and_past(self):
        path = self.add("plan", "晚饭后散步")
        self.add("past", "上课总犯困")
        for _ in range(2):
            self.c.patch(path, json=dict(confirmed=True, done=True))
        result = self.ask("这周计划进展怎样", ["plan", "past"]).json
        self.assertIn("打卡 1 天", result["answer"])
        self.assertNotIn("犯困", str(result))
        self.c.patch(path, json=dict(confirmed=True, done=False))
        self.assertIn("打卡 0 天", self.ask("打卡进展", ["plan"]).json["answer"])
        past = self.ask("之前那个问题又出现了", ["plan", "past"]).json
        self.assertIn("上课总犯困", past["answer"])
        self.assertNotIn("散步", str(past))

    def test_tool_loop_and_minimum_context(self):
        self.add("habit", "睡前喝咖啡")
        self.add("drug", "药物隐私")
        self.add("habit", "每周游泳")
        seen = []
        def model(messages, tools, timeout):
            seen.append(json.dumps(messages, ensure_ascii=False))
            if tools:
                return {"tool_calls":[dict(type="function", id=str(i), function=dict(
                    name=t["function"]["name"], arguments=json.dumps({"memory":["habit"],"knowledge":True})))
                    for i, t in enumerate(tools)]}
            return dict(content="先记录睡前咖啡和入睡时间。")
        app.app.config["PERSONAL_MODEL"] = lambda: model
        result = self.ask("我白天困", ["habit"]).json
        self.assertEqual(result["mode"], "模型咨询")
        self.assertIn("模型调用", str(result["trace"]))
        self.assertNotIn("睡前喝咖啡", seen[0])
        self.assertIn("睡前喝咖啡", seen[-1])
        self.assertNotIn("药物隐私", str(seen))
        self.assertNotIn("游泳", str(seen))
        self.ask("周末好些", ["habit"], result["session_id"])
        self.assertIn("我白天困", seen[-1])
        self.assertNotIn("先记录睡前", seen[-1])
        self.c.delete(ROOT + "chat/" + result["session_id"])
        self.assertEqual(self.ask("继续", ["habit"], result["session_id"]).status_code, 409)

    def test_no_privilege_escalation_or_unsafe_answer(self):
        self.add("habit", "睡前喝咖啡")
        app.app.config["PERSONAL_MODEL"] = lambda: lambda *args: dict(tool_calls=[
            dict(type="function", id="x", function=dict(name="recall_memory", arguments="{}"))])
        self.assertFalse(self.ask("我犯困").json["facts"])
        self.add("preference", "膝盖不舒服")
        app.app.config["PERSONAL_MODEL"] = lambda: lambda *args: dict(content="深蹲不伤膝")
        self.assertNotIn("深蹲", self.ask("减脂计划", ["preference"]).json["answer"])
        app.app.config["PERSONAL_MODEL"] = lambda: lambda *args: dict(content="建议每日服用500mg")
        self.assertNotIn("500mg", self.ask("头疼怎么办").json["answer"])

    def test_sleep_claims_fall_back_to_records(self):
        app.app.config["PERSONAL_MODEL"] = lambda: lambda *args: dict(content="争取每晚睡满7小时，可能提示贫血。")
        result = self.ask("白天犯困", ["phone"], phone=[ROW]).json
        self.assertEqual(result["mode"], "睡眠记录核对")
        self.assertNotIn("贫血", result["answer"])
        self.assertIn("睡眠时长", result["answer"])
        self.assertIn("起床", result["answer"])

    def test_explicit_memory_draft_is_private(self):
        calls = []
        def model(messages, tools, timeout):
            calls.append(json.dumps(messages, ensure_ascii=False))
            return dict(content="请补充当天作息。")
        app.app.config["PERSONAL_MODEL"] = lambda: model
        self.assertEqual(self.ask("记住我每天喝茶").json["session_id"], "")
        first = self.ask("白天犯困").json
        calls.clear()
        draft = self.ask("请记住我晚上九点喝咖啡", sid=first["session_id"]).json
        self.assertEqual(draft["draft"], dict(kind="habit", text="我晚上九点喝咖啡"))
        self.assertFalse(calls)
        self.assertEqual(self.c.get(ROOT + "memory").json["items"], [])
        self.ask("周末好些", sid=draft["session_id"])
        self.assertNotIn("九点喝咖啡", str(calls))

    def test_plan_constraints_and_general_knowledge(self):
        self.add("preference", "不喜欢跑步")
        self.add("basic", "个人背景不应出现在一般问题")
        scopes = ["preference", "basic"]
        first = self.ask("我想减脂，帮我制订计划", scopes).json
        follow = self.ask("我晚上七点以后才有时间", scopes, first["session_id"]).json
        self.assertIn("晚上七点以后", follow["answer"])
        self.assertIn("散步", follow["answer"])
        self.assertFalse(self.ask("规律运动有哪些好处？", scopes).json["facts"])

    def test_inflight_lock(self):
        def lock(*args):
            self.c.post("/api/profile", json=dict(action="lock"))
            return dict(content="不应返回")
        app.app.config["PERSONAL_MODEL"] = lambda: lock
        result = self.ask("困")
        self.assertEqual(result.status_code, 409)
        self.assertNotIn("不应返回", str(result.json))
