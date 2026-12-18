"""私人助手对话验收。使用独立临时档案、可控时钟和脚本模型。"""

import os
import sys
import tempfile
from pathlib import Path
from datetime import datetime, timedelta
import secrets
import json
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, ENABLE_RAG="public", ENABLE_OCR="0", LLM_BASE_URL=""):
    import app
    import routine
    import companion


def skill(name, **fields):
    return dict(tool_calls=[dict(type="function", id=secrets.token_hex(4),
                                function=dict(name=name, arguments=json.dumps(fields)))])


class AssistantTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "profile.sqlite"
        self.now = datetime(2025, 3, 4, 10, 0)
        self.model = Mock(return_value={"content": "没有资料"})
        for p in (
            patch.dict(
                app.app.config,
                TESTING=True,
                HEALTH_DB=str(self.path),
                MODEL_LOCATION="https://example.invalid",
                PERSONAL_MODEL=lambda: self.model,
            ),
            patch.object(routine, "now", side_effect=lambda: self.now),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.user = dict(name=secrets.token_hex(9), password=secrets.token_hex(12))
        self.signin("create")
        self.setmode()

    def signin(self, action):
        self.c = app.app.test_client()
        res = self.c.post("/api/profile", json=dict(action=action, **self.user))
        self.c.environ_base["HTTP_X_HEALTH_VIEW"] = res.headers["X-Health-View"]
        self.sid = ""

    def setmode(self, mode="local", learn=True, follow=True):
        self.mode = mode
        res = self.c.post(
            "/api/personal/settings", json=dict(confirmed=True, mode=mode, learn=learn, follow=follow)
        )
        self.assertEqual(res.status_code, 200, res.json)
        self.sid = ""

    def ask(self, q, **kw):
        res = self.c.post(
            "/api/personal/chat",
            json=dict(question=q, mode=self.mode, assistant=True, session_id=self.sid, **kw),
        )
        self.assertEqual(res.status_code, 200, res.json)
        self.sid = res.json["session_id"]
        return res.json

    def notes(self):
        return self.c.get("/api/personal/memory").json["items"]

    def record(self, code="SLEEP", value="6", unit="小时", days=0):
        row = dict(code=code, value=value, unit=unit, date=str(self.now.date() - timedelta(days=days)))
        self.assertEqual(
            self.c.post("/api/records", json=dict(records=[row], confirmed=True)).status_code, 200
        )

    def jobs(self):
        return self.c.get("/api/personal/jobs").json["jobs"]

    def create_job(self, kind="notify", when="10:01", cadence="daily"):
        result = self.c.post(
            "/api/personal/jobs",
            json=dict(
                confirmed=True,
                action="create",
                task="虚构健康记录",
                when=when,
                cadence=cadence,
                job_type=kind,
            ),
        )
        self.assertEqual(result.status_code, 200, result.json)
        return next(j for j in self.jobs() if j["job_type"] == kind)

    def run_jobs(self):
        import clock_reminders
        import profiles
        from flask import g

        with app.app.test_request_context("/"):
            g.token = self.c.get_cookie(profiles.COOKIE).value
            g.client = profiles._clients[g.token]
            check = lambda: None
            clock_reminders.run_due(lambda job: companion.execute_scheduled(job, check), check)

    def test_model_owns_intent(self):
        self.setmode("private")
        self.model.side_effect = [
            skill("draft_reminder", task="测血糖", when="10:00", cadence="daily", start="auto"),
            skill("list_tasks"),
            skill("reschedule", index="1", when="20:30", cadence="135", start="auto"),
            skill("list_tasks"),
            skill("manage_task", action="pause", index="1"),
            skill("list_tasks"),
            skill("manage_task", action="resume", index="1"),
            skill("list_tasks"),
            skill("manage_task", action="delete", index="1"),
        ]
        with patch.object(companion, "plan_control", side_effect=AssertionError), patch.object(
            companion, "measure_request", side_effect=AssertionError
        ), patch.object(companion, "reminder", side_effect=AssertionError):
            result = self.ask("每天十点提醒我测血糖")
            self.assertEqual(result["proposal"]["job"]["at"], "2025-03-05T10:00")
            self.assertFalse(self.jobs())
            self.ask("确认保存")
            self.assertEqual(len(self.jobs()), 1)
            self.assertFalse(self.notes())
            self.ask("换到一三五晚上八点半")
            self.ask("好")
            self.assertEqual(self.jobs()[0]["days"], [1, 3, 5])
            self.assertEqual(self.jobs()[0]["at"], "2025-03-05T20:30")
            for q, status in [("先停停", "paused"), ("继续吧", "active"), ("删掉它", "")]:
                self.ask(q)
                self.ask("确认保存")
                self.assertEqual([j["status"] for j in self.jobs()], [status] if status else [])

    def test_no_fallback_and_no_unconfirmed_action(self):
        self.setmode("private")
        self.model.side_effect = TimeoutError
        r = self.ask("帮我做个运动计划，提醒我打卡")
        self.assertEqual(r["mode"], "未完成")
        self.assertNotIn("proposal", r)
        self.assertFalse(self.jobs())
        self.assertFalse(self.notes())
        self.setmode("temporary")
        self.model.side_effect = [
            skill("draft_reminder", task="起床", when="07:30", cadence="weekdays", start="auto")
        ]
        self.assertEqual(self.ask("工作日七点半叫我")["mode"], "提醒未保存")
        self.assertFalse(self.jobs())

    def test_task_conflict_duplicate_and_isolation(self):
        j = self.create_job()
        data = dict(confirmed=True, action="pause", id=j["id"], version=j["version"])
        self.assertEqual(
            self.c.post(
                "/api/personal/jobs",
                json=dict(
                    confirmed=True,
                    action="create",
                    task=j["task"],
                    when="10:01",
                    cadence="daily",
                    job_type="notify",
                ),
            ).status_code,
            400,
        )
        self.assertEqual(self.c.post("/api/personal/jobs", json=data).status_code, 200)
        self.assertEqual(self.c.post("/api/personal/jobs", json=dict(data, action="delete")).status_code, 400)
        self.assertNotIn(j["task"].encode(), self.path.read_bytes())
        self.signin("unlock")
        self.assertEqual(self.jobs()[0]["status"], "paused")
        self.user = dict(name=secrets.token_hex(9), password=secrets.token_hex(12))
        self.signin("create")
        self.assertFalse(self.jobs())

    def test_due_and_weekdays(self):
        import clock_reminders as clock

        self.now = datetime(2025, 3, 7, 18, 30)
        self.assertEqual(clock.draft("下班", "weekdays", "12:00")["job"]["at"], "2025-03-10T12:00")
        self.assertEqual(
            clock.draft("休息", "67", "12:00", "notify", "2025-03-16")["job"]["at"], "2025-03-16T12:00"
        )
        with self.assertRaises(ValueError):
            clock.draft("错误", "once", "2025-03-07T12:00")
        j = self.create_job(when="18:31")
        self.assertEqual(len(clock.notification_times([j], self.now)), 30)
        self.now += timedelta(days=3, minutes=2)
        self.run_jobs()
        self.run_jobs()
        j = self.jobs()[0]
        self.assertEqual(len(j["runs"]), 1)
        self.assertEqual(j["at"], "2025-03-11T18:31")
        self.assertTrue(j["unread"])
        self.assertTrue(j["runs"][0]["ok"])

    def test_scheduled_read_only_and_failure(self):
        self.setmode("private")
        self.record()
        self.create_job("agent")
        self.create_job("weekly", "2025-03-04T10:01", "once")
        self.model.side_effect = [skill("weekly_summary")]
        self.now += timedelta(minutes=2)
        self.run_jobs()
        self.assertEqual(self.model.call_count, 1)
        tools = {t["function"]["name"] for t in self.model.call_args.args[1]}
        self.assertTrue(
            {
                "change_plan",
                "revise_plan",
                "draft_reminder",
                "schedule_agent",
                "remember_fact",
                "save_measurement",
            }.isdisjoint(tools)
        )
        self.assertEqual({j["status"] for j in self.jobs()}, {"active", "done"})
        for j in self.jobs():
            self.assertIn("睡眠", j["runs"][0]["result"])
        self.now += timedelta(days=1)
        self.setmode("local")
        self.run_jobs()
        active = next(j for j in self.jobs() if j["status"] == "active")
        self.assertFalse(active["runs"][-1]["ok"])
        self.assertEqual(self.model.call_count, 1)

    def test_skill_discovery_and_private_library(self):
        import io

        self.setmode("private", learn=False)
        skills = self.c.get("/api/personal/skills").json["skills"]
        guide = next(k for k, v in skills.items() if "睡眠" in v["title"])
        path = "/api/personal/library"
        text = "上夜班期间，卧室临街，睡眠容易被打断。"
        preview = self.c.post(path, data={"file": (io.BytesIO(text.encode()), "demo.txt")})
        self.assertEqual(preview.json["pages"], [text])
        self.assertFalse(self.c.get(path).json["items"])
        doc = dict(title="睡眠观察", pages=["第一页", text], confirmed=True)
        self.assertEqual(self.c.post(path, json=dict(doc, title="姓名：测试")).status_code, 400)
        self.assertEqual(self.c.post(path, json=doc).status_code, 200)
        self.assertNotIn(text.encode(), self.path.read_bytes())
        self.model.side_effect = [
            skill("load_skill", skill=guide),
            skill("search_library", query="睡眠"),
            skill("finish_research"),
            dict(content="你记录过卧室临街。"),
        ]
        r = self.ask("看看我上传的资料，影响我睡觉的因素有哪些")
        self.assertIn("第 2 页", str(r["facts"]))
        self.assertIn(text, str(r["facts"]))
        self.assertIn("加载技能", str(r["trace"]))
        self.model.side_effect = [skill("respond", message="您好")]
        self.sid = ""
        self.ask("您好", scope=["records"])
        self.assertNotIn("search_library", [f["function"]["name"] for f in self.model.call_args.args[1]])
        doc_id = self.c.get(path).json["items"][0]["id"]
        self.assertEqual(
            self.c.post(path, json=dict(id=doc_id, confirmed=True, action="delete")).status_code, 200
        )
        self.assertFalse(self.c.get(path).json["items"])

    def test_plan_revision_from_model_retains_progress(self):
        self.setmode("private", learn=False)
        self.model.side_effect = [
            skill("draft_plan", topic="睡眠", step="起床时记录感受。", prompt="醒来感觉怎样？", days="3"),
            skill("finish_research"),
            dict(content="可以先试试。"),
            skill("list_plans"),
            skill("change_plan", index="1", operation="check"),
            skill("list_plans"),
            skill("revise_plan", index="1", step="午休后回顾睡眠。", prompt="午休方便吗？"),
            skill("finish_research"),
            dict(content="试试午休。"),
        ]
        for q in ("睡眠计划", "帮我打卡", "调整到中午"):
            self.assertIn("proposal", self.ask(q))
            self.ask("好")
        self.assertTrue(self.notes()[0]["today"])
        self.assertIn("午休", self.notes()[0]["text"])

    def test_change_followup_after_plan(self):
        self.setmode("private", learn=False)
        self.model.side_effect = [
            skill("draft_plan", topic="活动", step="午休时轻松走动。", prompt="活动方便吗？", days="3"),
            skill("finish_research"),
            dict(content="可以先试试。"),
            skill("list_plans"),
            skill("schedule_followup", index="1", due="2025-03-06T15:00"),
        ]
        self.ask("帮我做个活动计划")
        self.ask("确认保存")
        self.assertNotEqual(self.notes()[0]["due"], "2025-03-06T15:00")
        self.ask("改到后天下午三点回访我")
        self.ask("好")
        self.assertEqual(self.notes()[0]["due"], "2025-03-06T15:00")

    def test_invalid_plan_is_returned_to_model(self):
        self.setmode("private", learn=False)
        self.model.side_effect = [
            skill("draft_plan", topic="活动", step="剧烈冲刺", prompt="如何？", days="3"),
            skill("draft_plan", topic="活动", step="午休时轻松走动。", prompt="活动方便吗？", days="3"),
            skill("finish_research"),
            dict(content="请核对下方行动。"),
        ]
        result = self.ask("帮我制订活动计划")
        self.assertIn("未通过核对", str(result["trace"]))
        self.assertIn("轻松", result["proposal"]["text"])
        self.assertNotIn("冲刺", str(result))
        self.assertFalse(self.notes())

    def test_job_start_day_and_invalid_parameters(self):
        data = dict(
            confirmed=True,
            action="create",
            job_type="notify",
            task="散步",
            cadence="daily",
            when="10:30",
            start="2025-03-06",
        )
        for bad in [
            dict(start=[]),
            dict(when="25:16"),
            dict(cadence="0"),
            dict(job_type=[]),
            dict(confirmed=False),
        ]:
            self.assertEqual(self.c.post("/api/personal/jobs", json=dict(data, **bad)).status_code, 400)
        self.assertEqual(self.c.post("/api/personal/jobs", json=data).status_code, 200)
        self.assertEqual(self.jobs()[0]["at"], "2025-03-06T10:30")

    def test_pdf_preview_no_silent_write(self):
        import fitz
        import io

        path = "/api/personal/library"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((70, 70), "HbA1c 5.5 %")
            result = self.c.post(path, data={"file": (io.BytesIO(doc.tobytes()), "example.pdf")})
        self.assertIn("5.5 %", result.json["pages"][0])
        self.assertFalse(self.c.get(path).json["items"])

    def test_revoke_correct_and_expire(self):
        self.ask("最近是考试周，我每天晚上喝咖啡")
        self.assertEqual(len(self.notes()), 2)
        change = self.ask("我现在不再喝咖啡了")["changes"][0]
        self.assertNotIn("previous", self.notes()[0])
        self.assertEqual(len(self.notes()), 2)
        self.assertNotIn("每天晚上", self.ask("我的习惯")["answer"])
        for expect in (200, 409):
            self.assertEqual(
                self.c.post("/api/personal/undo", json=dict(change, confirmed=True)).status_code, expect
            )
        self.assertIn("每天晚上", self.ask("我的习惯")["answer"])
        self.now += timedelta(days=14)
        self.assertNotIn("考试周", self.ask("我的习惯")["answer"])
        self.assertNotIn("咖啡".encode(), self.path.read_bytes())
        self.model.assert_not_called()

    def test_new_session_and_local_mode(self):
        self.ask("我每天晚上喝咖啡")
        self.signin("unlock")
        self.assertEqual(self.c.get("/api/personal/settings").json["mode"], "local")
        self.assertIn("咖啡", str(self.ask("我最近上课总犯困，怎么办？")["facts"]))
        self.assertEqual(self.c.post("/api/chat", json={}).status_code, 403)
        self.model.assert_not_called()
        self.setmode("temporary")
        with patch.object(companion, "get_items", side_effect=AssertionError), patch.object(
            companion, "get_records", side_effect=AssertionError
        ):
            self.assertFalse(self.ask("我最近上课总犯困")["facts"])
        self.assertEqual(len(self.notes()), 2)

    def test_clinical_and_bystander(self):
        for text in (
            "我妈对青霉素过敏",
            "如果我每天晚上喝咖啡",
            "我每天跑步，不要记住",
            "最近是考试周，临时咨询",
        ):
            self.ask(text)
        self.assertFalse(self.notes())
        self.assertEqual(self.ask("我对青霉素过敏")["proposal"]["kind"], "allergy")
        self.assertFalse(self.notes())
        self.ask("好")
        self.assertIn("青霉素", self.ask("头疼能吃布洛芬吗？")["answer"])
        self.assertEqual(self.ask("我突然剧烈头痛")["mode"], "紧急提示")
        self.assertEqual(self.ask("我妈最近也头痛")["facts"], [])
        self.model.assert_not_called()

    def test_stale_proposal(self):
        self.ask("我对青霉素过敏")
        self.record()
        self.assertEqual(self.ask("好")["mode"], "重新核对")
        self.assertFalse(self.notes())

    def test_remembered_limits(self):
        self.ask("我的膝盖以前受过伤")
        self.ask("确认保存")
        r = self.ask("我想制定运动计划")
        self.assertEqual(r["mode"], "活动限制核对")
        self.assertIn("医生", r["proposal"]["text"])

    def test_daily_adaptation(self):
        self.record()
        self.assertEqual(self.ask("我最近上课总犯困，怎么改善？")["proposal"]["days"], 3)
        self.ask("好")
        self.assertTrue(self.notes()[0]["adaptive"])
        self.ask("今天打卡")
        self.assertTrue(self.notes()[0]["today"])
        self.now += timedelta(days=3)
        due = self.c.get("/api/personal/due").json["due"][0]
        self.assertIn("6 小时", str(due["stats"]))
        self.ask("今天不再喝咖啡了")
        self.assertTrue(self.c.get("/api/personal/due").json["due"])
        self.ask("最近没改善", review=due["id"], cycle=due["cycle"])
        plan = next(x for x in self.notes() if x["kind"] == "plan")
        self.assertEqual(plan["repeat"], 3)
        self.now += timedelta(days=3)
        self.assertIn("暂停", self.ask("还是没改善")["answer"])
        self.assertFalse(self.c.get("/api/personal/due").json["due"])

    def test_reschedule_check_and_cancel(self):
        self.ask("明天早上八点提醒我记录睡眠")
        self.assertEqual(self.notes()[0]["due"], "2025-03-05T08:00")
        self.ask("回访改到三天后")
        self.assertEqual(self.notes()[0]["due"], "2025-03-07T10:00")
        self.ask("运动打卡")
        self.assertFalse(self.notes()[0]["today"])
        self.ask("取消睡眠回访")
        self.assertFalse(self.notes()[0]["due"])

    def test_existing_plan_ambiguity(self):
        self.ask("明天提醒我记录睡眠")
        self.ask("明天提醒我记录运动")
        self.now += timedelta(days=1)
        self.assertEqual(self.ask("好多了")["mode"], "核对计划")
        self.assertEqual(len(self.c.get("/api/personal/due").json["due"]), 2)

    def test_adjust_without_repeat(self):
        self.setmode(follow=False)
        self.record("WEIGHT", "65", "kg")
        self.assertNotEqual(self.ask("我想制定一周运动计划")["mode"], "记录分析")
        r = self.ask("我晚上七点后才有空，不喜欢跑步")
        self.assertIn("散步", r["proposal"]["text"])
        self.ask("好")
        self.assertFalse(self.notes()[0]["due"])
        self.ask("好")
        self.assertEqual(sum(x["kind"] == "plan" for x in self.notes()), 1)

    def test_recent_and_visit(self):
        self.ask("我最近上课总犯困，怎么办？")
        self.ask("好")
        self.ask("打卡")
        self.assertIn("犯困", self.ask("帮我整理就诊小结")["answer"])
        self.sid = ""
        self.assertIn("睡眠", self.ask("我上次问过什么")["answer"])

    def test_values_and_report(self):
        self.assertIn("proposal", self.ask("帮我记录今天体重 66 kg"))
        self.assertFalse(self.c.get("/api/records").json["records"])
        self.ask("好")
        self.record("WEIGHT", "68", "kg", days=8)
        self.assertIn("下降 2 kg", self.ask("我最近瘦了多少？")["answer"])
        self.record("ALT", "28", "U/L")
        r = self.ask("解释报告\nALT 35 U/L\n姓名 某某")
        self.assertIn("+7 U/L", r["answer"])
        self.assertNotIn("某某", str(r))
        self.assertTrue(r["references"])
        self.assertIn("BMI", self.ask("我身高 170 cm 体重 65 kg，算一下 BMI")["answer"])

    def test_current_values_across_turns(self):
        self.setmode("private")
        self.model.side_effect = [
            skill("observe"), skill("finish_research"),
            skill("recall", code="HEIGHT", unit="standard"), skill("finish_research"),
            skill("calculate_bmi"), skill("finish_research"),
            skill("recall", code="WEIGHT", unit="standard"), skill("finish_research"),
            skill("recall", code="HEIGHT", unit="standard"), skill("finish_research"),
            skill("observe"), skill("finish_research"),
            skill("calculate_bmi"), skill("finish_research"),
        ]
        with patch.object(companion, "get_records", side_effect=AssertionError):
            first = self.ask("我身高175 体重70kg")
            self.assertIn("175", first["answer"])
            self.assertNotIn("运动", first["answer"])
            self.assertIn("175", self.ask("我身高多少")["answer"])
            result = self.ask("我bmi多少？")
            self.assertIn("22.9", result["answer"])
            self.assertIn("本次对话", str(result["trace"]))
            self.assertIn("计算 BMI", str(result["trace"]))
            self.assertIn("70", self.ask("那我多重呢？")["answer"])
            self.assertIn("175", self.ask("还记得我多高吗")["answer"])
            self.ask("体重改成了72公斤")
            self.assertIn("23.5", self.ask("算下我的体质指数")["answer"])
        self.assertEqual(self.model.call_count, 14)
        self.assertFalse(self.notes())
        self.assertFalse(self.c.get("/api/records").json["records"])

    def test_semantic_selection_and_tool_feedback(self):
        self.setmode("private")
        chain = []
        def choose(messages, specs, timeout):
            if not specs:
                if "草稿" in messages[1]["content"]:
                    return dict(content='{"items":[[1,"S",1,1]]}')
                return {"content": "BMI 只能用于初筛。"}
            choice = ["observe", "calculate_bmi", "search_knowledge", "finish_research"][len(chain)]
            chain.append((choice, messages[-1]["content"]))
            return skill(choice)
        self.model.side_effect = choose
        r = self.ask("我高1米80，秤上读到144斤，体质指数算出来多少，能说明什么？")
        self.assertEqual(len(chain), 4)
        self.assertIn("72", chain[1][1])
        self.assertIn("22.2", chain[2][1])
        self.assertIn("BMI", chain[3][1])
        self.assertIn("22.2", r["answer"])
        self.assertTrue(r["references"])
        self.assertNotIn("本机处理", str(r["trace"]))

    def test_model_chosen_read_and_correction(self):
        self.setmode("private")
        self.model.side_effect = [
            skill("observe"), skill("finish_research"),
            skill("observe"), skill("calculate_bmi"), skill("finish_research"),
            skill("interpret_bmi"), skill("finish_research"),
            skill("recall", code="WEIGHT", unit="jin"), skill("finish_research"),
        ]
        self.ask("身高1米75，体重70公斤")
        self.assertIn("23.5", self.ask("秤不准，是144斤，麻烦重算")["answer"])
        self.assertIn("20 岁", self.ask("落在哪一档")["answer"])
        self.assertIn("144 斤", self.ask("称上的数换成市斤呢")["answer"])

    def test_tool_boundary_and_clarification(self):
        self.setmode("temporary")
        self.model.side_effect = [skill("clarify", question="从什么时候开始的？"),
                                  skill("read_measurements", code="WEIGHT")]
        self.assertEqual(self.ask("有点不舒服")["mode"], "需要补充")
        with patch.object(companion, "get_records", side_effect=AssertionError):
            result = self.ask("刚刚")
            self.assertEqual(result["mode"], "未完成")
            self.assertNotIn("proposal",result)
        messages, specs, _ = self.model.call_args.args
        self.assertIn("从什么时候开始的", messages[1]["content"])
        self.assertNotIn("read_measurements", [s["function"]["name"] for s in specs])

    def test_past_request_is_not_replayed_as_new(self):
        self.setmode("private")
        self.model.side_effect = [
            skill("search_knowledge"), skill("finish_research"), dict(content="晚上少喝咖啡。"),
            dict(content='{"items":[[1,"S",1,1]]}'),
            skill("weekly_summary"), skill("observe"), skill("finish_research"),
        ]
        self.ask("咖啡会影响睡眠吗？")
        self.assertEqual(self.ask("这周过得怎么样")["mode"], "健康周报")
        result = self.ask("今天称了一下，74公斤")
        self.assertIn("74", result["answer"])
        self.assertNotIn("proposal", result)
        messages = self.model.call_args.args[0]
        self.assertNotIn("咖啡", str(messages))
        self.assertIn("今天称了一下", str(messages))

    def test_history_retrieved_only_when_selected(self):
        self.setmode("private", learn=False)
        self.model.side_effect = [
            skill("clarify", question="大概多久了？"),
            skill("recall_dialog", turn="1"), skill("finish_research"), dict(content="你说的是白天犯困。")
        ]
        self.ask("白天总是犯困")
        r = self.ask("我之前说的是什么来着？")
        self.assertIn("白天总是犯困", str(r["facts"]))
        self.assertIn("核对本次对话原文", str(r["trace"]))

    def test_unverified_model_numbers_cannot_write(self):
        self.setmode("private", learn=False)
        self.model.side_effect = [skill("observe", value=99), skill("respond",message="你好"), skill("calculate_bmi"), skill("finish_research")]
        self.ask("天气不错")
        answer = self.ask("体质指数还有数据吗")["answer"]
        self.assertIn("身高", answer)
        self.assertNotIn("99", answer)
        self.assertFalse(self.c.get("/api/records").json["records"])

    def test_plan_tool_result_precedes_save(self):
        self.setmode("private", learn=False)
        self.model.side_effect = [skill("draft_plan", topic="睡眠", step="睡前记下困意。", prompt="睡前感觉怎样？", days="3"), skill("finish_research"),
                                  dict(content="先记录作息。")]
        response = self.ask("作息能帮我安排下吗")
        self.assertEqual(response["proposal"]["topic"], "睡眠")
        self.assertIn("待确认行动", self.model.call_args_list[1].args[0][-1]["content"])
        self.assertFalse(self.notes())
        self.ask("好")
        self.assertEqual(self.notes()[0]["kind"], "plan")

    def test_partial_bmi_and_isolation(self):
        self.setmode("temporary")
        self.model.side_effect = [
            skill("observe"), skill("finish_research"), skill("calculate_bmi"),skill("finish_research"),
            skill("observe"),skill("calculate_bmi"),skill("finish_research"),
            skill("recall",code="HEIGHT",unit="standard"),skill("finish_research"),
            skill("observe"),skill("finish_research"),skill("calculate_bmi"),skill("finish_research")
        ]
        with patch.object(companion, "get_records", side_effect=AssertionError):
            self.ask("我的身高是1.8米")
            need = self.ask("BMI呢？")["answer"]
            self.assertIn("体重", need)
            self.assertNotIn("两次", need)
            self.assertIn("22.2", self.ask("72kg")["answer"])
            self.sid = ""
            self.assertNotIn("180", self.ask("我身高多少")["answer"])
            self.ask("身高180厘米，体重72公斤，不要记录")
            self.assertNotIn("22.2", self.ask("我的BMI是多少")["answer"])

    def test_current_vs_change(self):
        self.record("HEIGHT", "180", "cm")
        self.record("WEIGHT", "78", "kg", days=4)
        self.record("WEIGHT", "75", "kg")
        self.assertIn("75", self.ask("我的体重是多少？")["answer"])
        self.ask("我现在体重72千克")
        self.assertIn("22.2", self.ask("帮我计算BMI")["answer"])
        self.assertIn("下降 3 kg", self.ask("最近两次体重变化了多少")["answer"])
        self.assertIn("72", self.ask("我体重多少")["answer"])
        self.record("HEART_RATE", "68", "bpm")
        self.assertIn("68", self.ask("我的心率多少")["answer"])

    def test_no_invented_measurements(self):
        for msg in ("我朋友身高180cm，体重72kg", "假如身高180厘米体重72公斤",
                    "腰围180cm，体重72kg", "身高180厘米，目标体重72kg",
                    "身高180厘米，体重72kg或75kg", "身高180厘米，体重72"):
            self.sid = ""
            self.ask(msg)
            answer = self.ask("我BMI多少？")["answer"]
            self.assertNotIn("22.2", answer)
            self.assertNotIn("两次", answer)
        self.ask("身高180厘米，体重72kg")
        self.assertEqual(self.ask("突然剧烈头痛，我BMI是多少")["mode"], "紧急提示")
        self.assertNotIn("22.2", self.ask("我BMI多少？")["answer"])

    def test_mixed_units_and_duplicate_dates(self):
        self.record("HBA1C", "6", "%")
        self.record("HBA1C", "42", "mmol/mol", days=2)
        self.assertIn("单位不同", self.ask("我最近两次糖化血红蛋白变化了多少")["answer"])
        self.record("HBA1C", "7", "%")
        self.assertIn("同日", self.ask("比较最近两次糖化血红蛋白")["answer"])

    def test_tool_loop(self):
        self.setmode("private")
        self.record("WEIGHT", "65", "kg")
        self.record("WEIGHT", "67", "kg", days=2)
        steps = []

        def invoke(messages, specs, timeout):
            names = [s["function"]["name"] for s in specs]
            steps.append((names, messages[-1]["content"]))
            name = ["read_measurements", "compare_measurements", "finish_research"][len(steps) - 1]
            return dict(
                tool_calls=[
                    dict(
                        type="function",
                        id=str(len(steps)),
                        function=dict(
                            name=name, arguments=json.dumps(dict(code="WEIGHT") if len(steps) < 3 else {})
                        ),
                    )
                ]
            )

        self.model.side_effect = invoke
        r = self.ask("最近瘦了多少？")
        self.assertNotIn("compare_measurements", steps[0][0])
        self.assertIn("compare_measurements", steps[1][0])
        self.assertIn("67", steps[1][1])
        self.assertIn("下降 2", r["answer"])
        self.assertTrue(all(x.startswith("模型调用") for x in r["trace"][:2]))

    def test_forbidden_and_changed_endpoint(self):
        self.setmode("private")
        self.record("WEIGHT", "65", "kg")
        self.model.return_value = {
            "tool_calls": [
                dict(
                    type="function",
                    id="x",
                    function=dict(name="read_measurements", arguments='{"code":"WEIGHT"}'),
                )
            ]
        }
        r = self.ask("什么是糖化血红蛋白？")
        self.assertFalse(r["facts"])
        self.assertNotIn("65 kg", str(r))
        with patch.dict(app.app.config, MODEL_LOCATION="https://another.invalid"):
            self.assertEqual(self.c.get("/api/personal/settings").json["mode"], "local")
            self.assertEqual(
                self.c.post(
                    "/api/personal/chat", json=dict(question="你好", assistant=True, mode="private")
                ).status_code,
                409,
            )

    def test_manual_scope(self):
        self.ask("我每天喝咖啡")
        self.sid = ""
        self.record()
        r = self.ask("我最近一直犯困", scope=["records"])
        self.assertNotIn("咖啡", str(r["facts"]))
        self.assertNotIn("proposal", r)
        self.assertEqual(len(self.notes()), 1)

    def test_simplify_saved_plan(self):
        self.ask("帮我制订运动计划")
        self.ask("好")
        self.ask("打卡")
        plan = self.notes()[0]
        self.assertEqual(self.ask("运动计划太复杂了")["proposal"]["kind"], "adjust")
        self.ask("好")
        self.assertTrue(self.notes()[0]["today"])
        self.assertIn("只记录", self.notes()[0]["text"])
        self.assertEqual(self.notes()[0]["due"], plan["due"])

    def test_decline_no_reminder(self):
        self.ask("帮我制订睡眠计划")
        self.ask("先不了")
        self.ask("好")
        self.assertFalse(self.notes())

    def test_revise_unfounded_clock_time(self):
        self.setmode("private")
        self.model.side_effect = [
            skill("search_knowledge"), skill("finish_research"),
            {"content": "建议提前到下午3点前喝咖啡。"},
            {"content": "避免在睡前喝咖啡。"},
            dict(content='{"items":[[1,"S",1,1]]}'),
        ]
        result = self.ask("晚上喝咖啡会影响睡眠吗？")
        self.assertNotIn("3点", result["answer"])
        self.assertIn("重新组织回答", str(result["trace"]))
        self.assertEqual(self.model.call_count, 5)
        self.assertIn("避免在睡前喝咖啡", result["references"][0]["support"][0]["claim"])

    def test_incomplete_week(self):
        chart = {"series": [{"recent": {"count": 1}}]}
        self.assertTrue(companion.advisor.unsupported_detail("你近七天平均睡眠只有六小时。", [], [chart]))
        self.assertFalse(
            companion.advisor.unsupported_detail("近七天只记录了一天，无法判断整周情况。", [], [chart])
        )

    def test_skip_identifying_report(self):
        self.setmode("private")
        result = self.ask("请解释体检报告，姓名：示例，病历号：12345")
        self.assertEqual(result["mode"], "先去除身份信息")
        self.model.assert_not_called()
        self.assertFalse(self.notes())

    def test_single_night_and_changed_habit(self):
        self.record()
        self.ask("我每天晚上喝咖啡")
        self.ask("我现在不再喝咖啡了")
        r = self.ask("最近上课总犯困怎么办？")
        self.assertIn("只记了一晚", r["answer"])
        self.assertNotIn("每天晚上喝咖啡", r["answer"])
        self.assertNotIn("咖啡", r["proposal"]["text"])

    def test_cancel_during_turn(self):
        self.setmode("private")

        def logout(*args):
            self.c.post("/api/profile", json=dict(action="lock"))
            return {"content": "不应显示"}

        self.model.side_effect = logout
        r = self.c.post(
            "/api/personal/chat",
            json=dict(question="我每天喝咖啡，怎么改善睡眠？", assistant=True, mode="private"),
        )
        self.assertEqual(r.status_code, 409)
        self.signin("unlock")
        self.assertFalse(self.notes())

    def test_semantic_memory_grounded_across_chats(self):
        self.setmode("private")
        self.model.side_effect = [
            skill("clarify", question="你想怎么安排活动？"),
            {
                "content": json.dumps(
                    {
                        "notes": [
                            {"part": 0, "slot": "commute"},
                            {"part": 1, "slot": "availability"},
                            {"part": 2, "slot": "setting"},
                            {"part": 99, "slot": "food"},
                        ]
                    }
                )
            },
            skill("clarify", question="下班后通常有空吗？"),
            {"content": json.dumps({"notes": [{"part": 0, "slot": "availability"}]})},
        ]
        self.ask("我平日通勤靠地铁，工作日只有午休能离开工位，室内比户外更适合我。")
        self.assertEqual(len(self.notes()), 3)
        self.ask("我改成下班后才方便离开工位")
        self.assertEqual(len(self.notes()), 3)
        self.setmode("local")
        answer = self.ask("给我一个运动计划")
        self.assertIn("离开工位", str(answer["facts"]))
        self.assertNotIn("只有午休", str(answer["facts"]))
        self.assertEqual(self.model.call_count, 4)

    def test_no_inferred_sensitive_or_void_memory(self):
        self.setmode("private")
        self.model.return_value = {
            "content": json.dumps(
                {
                    "notes": [
                        {"part": 0, "slot": "commute", "text": "伪造内容"},
                        {"part": False, "slot": "setting"},
                        {"part": 0, "slot": "drug"},
                    ]
                }
            )
        }
        self.ask("我平日通勤坐地铁")
        self.assertFalse(self.notes())
        self.ask("我平日通勤坐地铁，这次不要记录")
        self.ask("如果我每天开车通勤")
        self.ask("我妈早上通常搭地铁")
        self.assertFalse(self.notes())

    def test_model_tailored_plan_has_own_followup(self):
        self.setmode("private")

        self.model.side_effect = [
            skill("draft_plan", topic="活动", step="遛狗时身体允许就轻松走一段，记下感受。", prompt="遛狗时走起来感觉如何？",days="3"),
            skill("finish_research"), dict(content="先试一次轻松的活动。")
        ]
        result = self.ask("我想利用遛狗的机会制定个运动计划")
        self.assertIn("遛狗", result["proposal"]["text"])
        self.ask("好")
        self.now += timedelta(days=8)
        self.assertIn("遛狗", self.c.get("/api/personal/due").json["due"][0]["question"])

    def test_guard_limits_and_commute(self):
        from coach import Coach

        draft = dict(kind="plan", topic="活动", text="记下活动感受")
        for text in ["午休在地铁站走动并记录感受", "午休走5分钟后记录感受", "午休去跑步并记录感受"]:
            m = Mock(return_value={"content": json.dumps(dict(step=text, prompt="你今天感觉怎么样？"))})
            c = Coach(m, lambda: None, lambda label: None)
            plan = c.tailor(
                draft,
                "我不喜欢跑步，帮我做个运动计划",
                ["日常习惯（2025-02-05）我通勤靠地铁", "偏好与限制（2025-02-05）只有午休方便，在室内"],
                [],
            )
            self.assertIn("室内", plan["text"])
            self.assertNotIn("地铁", plan["text"])
            self.assertNotIn("5分钟", plan["text"])

    def test_review_adjustment_preserves_progress(self):
        self.ask("我想制定运动计划")
        self.ask("好")
        self.ask("打卡")
        self.now += timedelta(days=7)
        r = self.ask("运动没坚持，午休被临时会议占了")
        self.assertEqual(r["proposal"]["kind"], "adjust")
        self.assertNotIn("午休", r["proposal"]["text"])
        self.ask("好")
        item = self.notes()[0]
        self.assertEqual(len(item["reviews"]), 1)
        self.assertEqual(item["previous"], 1)
        self.assertIn("原地", item["text"])
        self.assertEqual(item["repeat"], 1)

    def test_drug_labels_and_denials(self):
        self.setmode("private")
        self.model.side_effect = [skill("remember_fact",kind="drug",quote="我正在服用华法林")]+[skill("check_medication") for _ in range(5)]
        self.ask("我正在服用华法林")
        self.ask("好")
        result = self.ask("我头痛可以吃布洛芬吗？")
        self.assertIn("出血", result["answer"])
        self.assertIn("dailymed.nlm.nih.gov", result["references"][0]["url"])
        self.assertEqual(self.model.call_count,2)
        self.assertNotIn("华法林",str(self.model.call_args.args[0]))
        self.sid = ""
        self.assertFalse(self.ask("布洛芬能吃吗？", scope=["history"])["references"])
        self.setmode("temporary")
        self.assertFalse(self.ask("我没在吃华法林，想问布洛芬")["references"])
        self.assertIn("禁忌", self.ask("非布司他和硫唑嘌呤可以一起吃吗")["answer"])
        self.assertIn("不能排除", self.ask("阿莫西林和布洛芬")["answer"])

    def test_multiple_medical_statements(self):
        r = self.ask("我对青霉素过敏，正在服用华法林，以前得过胃炎")
        self.assertEqual(r["proposal"]["kind"], "clinical")
        self.assertFalse(self.notes())
        self.ask("确认保存")
        self.assertEqual({n["kind"] for n in self.notes()}, {"allergy", "drug", "history"})
        self.assertIn("出血", self.ask("能吃布洛芬吗")["answer"])

    def test_drug_index_complete(self):
        from drug_labels import INDEX, NAMES, check

        self.assertEqual(len(INDEX), 49)
        for pair, rule in INDEX.items():
            q = "和".join(NAMES[d][0] for d in pair)
            refs = check(q, [])[1]
            self.assertEqual(len(refs), 1, q)
            self.assertIn(rule["id"], refs[0]["url"])
            en = " and ".join(d.replace("_", " ") for d in pair)
            self.assertEqual(len(check(en, [])[1]), 1, en)

    def test_new_sources(self):
        from daily import PRIMARY, matches

        self.assertEqual(len(PRIMARY), 31)
        for item in PRIMARY:
            phrase = item["keywords"].split()[0]
            self.assertEqual(matches(phrase + "怎么办")[0], item, phrase)
        self.assertIn("dry-eyes", self.ask("眼睛干涩怎么办")["references"][0]["url"])
        self.assertEqual(self.ask("耳鸣还突然听力下降")["mode"], "紧急提示")
        self.assertEqual(self.ask("鼻血止不住怎么办")["mode"], "紧急提示")
        self.assertIn("流动水", self.ask("烫伤该怎么办")["answer"])

    def test_queue_opt_in_and_cancel(self):
        import desktop_reminders

        with patch.object(desktop_reminders, "enabled", return_value=True), patch.object(
            desktop_reminders, "schedule", return_value=1
        ) as sync:
            self.ask("一周后提醒我记录睡眠")
            sync.assert_not_called()
            payload = dict(confirmed=True, mode="local", learn=True, follow=True, desktop=True)
            reply = self.c.post("/api/personal/settings", json=payload)
            self.assertEqual(reply.headers.get("X-Review-Queue"), "1")
            self.assertEqual(len(sync.call_args.args[1]), 1)
            self.assertTrue(all(isinstance(ts, int) for ts in sync.call_args.args[1]))
            self.sid = ""
            self.ask("取消睡眠回访")
            self.assertEqual(sync.call_args.args[1], [])
            sync.side_effect = RuntimeError
            reply = self.c.post("/api/personal/settings", json=dict(payload, desktop=False))
            self.assertEqual(reply.headers["X-Review-Queue"], "error")
            self.assertFalse(reply.json["desktop"])
