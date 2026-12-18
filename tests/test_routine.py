"""在临时档案上推进模拟时间，不修改系统时钟，也不调用外部模型。"""
import os
from datetime import datetime, timedelta, date
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, ENABLE_OCR="0", ENABLE_RAG="public", LLM_BASE_URL=""):
    import app
    import routine
    from daily import MANAGEMENT, matches


class RoutineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "demo.sqlite"
        self.time = datetime(2025, 2, 1, 10, 30)
        for guard in (patch.dict(app.app.config, TESTING=True, HEALTH_DB=str(self.path),
                                 PERSONAL_MODEL=lambda: None),
                      patch.object(routine, "now", side_effect=lambda: self.time)):
            guard.start()
            self.addCleanup(guard.stop)
        self.user = {"name":secrets.token_hex(10), "password":secrets.token_hex(16)}
        self.c = self.signin("create", self.user)
        self.url = "/api/personal/memory"

    def signin(self, action, user):
        c = app.app.test_client()
        r = c.post("/api/profile", json=dict(action=action, **user))
        c.environ_base["HTTP_X_HEALTH_VIEW"] = r.headers["X-Health-View"]
        return c

    def create(self, **options):
        r = self.c.post(self.url, json=dict(confirmed=True,kind="plan",text="调整睡眠和晚间咖啡",**options))
        self.assertEqual(r.status_code, 200, r.json)
        self.path_id = self.url + "/" + r.json["id"]

    def get(self):
        return self.c.get(self.url).json["items"][0]

    def act(self, action="check", **kw):
        return self.c.patch(self.path_id, json=dict(confirmed=True, action=action, **kw))

    def test_only_after_consent(self):
        self.create()
        self.assertFalse(self.get()["due"])
        for data in (dict(afterDays=3), dict(afterDays=True,consent=True), dict(afterDays=1,repeat=-1,consent=True),
                     dict(due="2025-01-01T08:00",consent=True), dict(due="2025-02-30T08:00",consent=True)):
            self.assertEqual(self.act("schedule",cycle="",schedule=data).status_code,400)
        self.assertFalse(self.get()["due"])
        self.assertEqual(self.act("schedule",cycle="",schedule=dict(consent=True,due="2025-02-01T11:00")).status_code,200)
        self.assertFalse(self.get()["pending"])
        self.time += timedelta(minutes=30)
        self.assertTrue(self.get()["pending"])

    def test_review_once_and_repeat(self):
        self.create(schedule=dict(consent=True,afterDays=3,repeat=7))
        first = self.get()
        self.assertEqual(first["topic"],"睡眠")
        cycle = first["cycle"]
        self.assertEqual(self.act("review",cycle=cycle,outcome="same").status_code,400)
        self.act(done=True)
        self.time += timedelta(days=4)
        self.assertTrue(self.get()["pending"])
        self.assertEqual(self.act("review",cycle=cycle,outcome="wrong").status_code,400)
        self.assertEqual(self.act("review",cycle=cycle,outcome="better",note="比上周入睡容易").status_code,200)
        self.assertEqual(self.act("review",cycle=cycle,outcome="same").status_code,400)
        self.c = self.signin("unlock", self.user)
        item = self.get()
        self.assertEqual(item["due"],"2025-02-12T10:30")
        self.assertEqual(item["reviews"][0]["count"],1)
        self.assertEqual(item["reviews"][0]["note"],"比上周入睡容易")
        for private in ["2025-02-12","晚间咖啡","比上周入睡容易"]:
            self.assertNotIn(private.encode(),self.path.read_bytes())
        answer = self.c.post("/api/personal/chat",json=dict(question="我随访情况怎么样",scope=["plan"])).json
        self.assertIn("有所改善",answer["answer"])
        self.assertNotIn("比上周入睡容易",str(answer))
        self.assertFalse(self.c.post("/api/personal/chat",json=dict(question="随访情况")).json["facts"])

    def test_snooze_cancel(self):
        self.create(schedule=dict(consent=True,afterDays=0))
        cycle = self.get()["cycle"]
        self.assertEqual(self.act("snooze",cycle=cycle).status_code,200)
        self.assertFalse(self.get()["pending"])
        self.assertEqual(self.act("cancel",cycle=cycle).status_code,400)
        self.assertEqual(self.act("cancel",cycle=self.get()["cycle"]).status_code,200)
        self.assertFalse(self.get()["due"])
        self.assertFalse(self.get()["reviews"])

    def test_worsening_and_danger(self):
        self.create(schedule=dict(consent=True,afterDays=0,repeat=1))
        reply = self.act("review",cycle=self.get()["cycle"],outcome="worse")
        self.assertIn("及时就医",reply.json["notice"])
        self.time += timedelta(days=1)
        reply = self.act("review",cycle=self.get()["cycle"],outcome="unsure",note="我突然胸痛")
        self.assertIn("120", reply.json["notice"])

    def test_history_after_edit_and_delete(self):
        self.create(schedule=dict(consent=True,afterDays=0))
        self.act(done=True)
        self.act(done=True)
        self.assertEqual(len(self.get()["days"]),1)
        self.act("review",cycle=self.get()["cycle"],outcome="same")
        self.time += timedelta(days=8)
        self.act(done=True)
        self.c.put(self.path_id,json=dict(kind="plan",text="每晚记睡眠",confirmed=True))
        item = self.get()
        self.assertEqual(item["previous"],1)
        self.assertEqual(len(item["days"]),1)
        self.assertEqual(len(item["reviews"]),1)
        self.assertFalse(item["due"])
        self.assertEqual(self.c.put(self.path_id,json=dict(kind="habit",text="转换",confirmed=True)).status_code,400)
        self.c.delete(self.path_id,json=dict(confirmed=True))
        self.assertFalse(self.c.get(self.url).json["items"])

    def test_isolation(self):
        self.create(schedule=dict(consent=True,afterDays=0))
        other = self.signin("create", dict(name=secrets.token_hex(10),password=secrets.token_hex(16)))
        self.assertEqual(other.patch(self.path_id,json=dict(confirmed=True,done=True)).status_code,404)
        self.assertFalse(other.get(self.url).json["items"])
        self.assertTrue(self.get()["pending"])
        self.assertFalse(self.get()["days"])

    def test_week_groups_dates_and_units(self):
        rows = [dict(code="GLU",date=str(self.time.date()-timedelta(days=d)),value=str(v),unit=unit)
                for d,v,unit in [(0,4,"mmol/L"),(0,6,"mmol/L"),(1,7,"mmol/L"),
                                  (8,100,"mg/dL"),(13,6,"mmol/L"),(14,9,"mmol/L")]]
        self.c.post("/api/records",json=dict(records=rows,confirmed=True))
        data = self.c.get("/api/personal/week/GLU").json
        self.assertEqual(len(data["dates"]),14)
        series = {r["unit"]:r for r in data["series"]}
        self.assertEqual(series["mmol/L"]["recent"],dict(count=2,average=6.0))
        self.assertEqual(series["mmol/L"]["previous"],dict(count=1,average=6.0))
        self.assertIsNone(series["mg/dL"]["recent"]["average"])
        self.assertEqual(series["mg/dL"]["previous"]["average"],100)

    def test_import_is_preview(self):
        head = "日期,指标,数值,单位\n"
        csv = head + "2025-01-01,步数,8500,步\n2025-01-01,步数,6000,步\n2025-01-02,血氧,98,%\n2025-01-02,体温,36.5,℃"
        def preview(text):
            return self.c.post("/api/personal/import",json=dict(text=text))
        self.assertEqual(preview(head + "步" * 22000).status_code, 400)
        data = preview(csv).json
        self.assertEqual([r["code"] for r in data["rows"]],["STEPS","SPO2","TEMP"])
        self.assertEqual(data["skipped"],[3])
        self.assertFalse(self.c.get("/api/records").json["records"])
        self.c.post("/api/records", json=dict(confirmed=True,records=data["rows"]))
        self.assertFalse(preview(csv).json["rows"])
        for row in ("步数,9.1,步","血氧,101,%","睡眠,7,分钟","步数,1,步,多余列","体温,99,℃"):
            self.assertEqual(preview(head+"2025-01-01,"+row).status_code,400)

    def test_weekly_chat_scope(self):
        self.create()
        self.act(done=True)
        rows = [dict(date=str(self.time.date()-timedelta(days=n)),code="SLEEP",unit="小时",value=str(val))
                for n,val in [(0,7),(1,6),(9,5)]]
        self.c.post("/api/records",json=dict(records=rows,confirmed=True))
        def ask(scope):
            return self.c.post("/api/personal/chat",json=dict(question="最近两周睡眠有什么变化？",scope=scope)).json
        self.assertFalse(ask([])["facts"])
        self.assertNotIn("6.5",ask(["plan"])["answer"])
        self.assertNotIn("晚间咖啡",ask(["records"])["answer"])
        result = ask(["plan","records"])
        self.assertIn("近七天平均 6.5",result["answer"])
        self.assertIn("前七天平均 5",result["answer"])
        self.assertIn("打卡 1 天",result["answer"])
        self.assertEqual(result["mode"],"本机周回顾")

    def test_weekly_chat_specific_indicator(self):
        self.create()
        self.c.post(self.url, json=dict(confirmed=True, kind="plan", text="记录空腹血糖"))
        rows = [dict(date=str(self.time.date()), code=code, unit="mmol/L", value=value)
                for code, value in [("FPG","5.2"), ("GLU","7.7")]]
        self.c.post("/api/records",json=dict(records=rows,confirmed=True))
        result = self.c.post("/api/personal/chat", json=dict(
            question="最近两周空腹血糖有什么变化？", scope=["records","plan"])).json
        self.assertIn("记录空腹血糖", result["answer"])
        self.assertIn("5.2", result["answer"])
        self.assertNotIn("7.7", result["answer"])
        self.assertNotIn("晚间咖啡", result["answer"])

    def test_review_adjustment_uses_knowledge(self):
        question = "我在执行的计划是「每天打卡睡眠日记」。最近一次自评没有明显变化，当时近七天打卡 0 天。根据这些情况，接下来我可以怎样调整？"
        result = self.c.post("/api/personal/chat", json=dict(question=question)).json
        self.assertTrue(result["references"])
        self.assertIn("睡眠日记", result["references"][0]["question"])
        self.assertNotIn("没有找到已授权的计划", result["answer"])
        danger = self.c.post("/api/personal/chat", json=dict(question=question+"我突然胸痛")).json
        self.assertEqual(danger["mode"], "紧急提示")

    def test_management_sources(self):
        for card in MANAGEMENT:
            with self.subTest(card=card["question"]):
                token = card["keywords"].split()[0]
                self.assertEqual(matches("请介绍"+token)[0]["url"],card["url"])
                self.assertTrue(card["url"].startswith("https://"))
