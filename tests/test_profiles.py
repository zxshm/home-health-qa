"""仅用临时目录、虚构账号和合成测量值验证档案边界。"""
import sqlite3
import os
import secrets
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, {"ENABLE_RAG": "public", "ENABLE_OCR": "0", "LLM_API_KEY": "",
                             "LLM_BASE_URL": "http://127.0.0.1:8000/v1", "LLM_MODEL": "test"}):
    import app
    from measurements import report_drafts


def record(day, val):
    return {"code": "ALT", "unit": "U/L", "date": day, "value": val, "reference": "7-40"}


class ProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "demo.sqlite3"
        config = patch.dict(app.app.config, HEALTH_DB=str(self.path), TESTING=True)
        config.start()
        self.addCleanup(config.stop)
        guard = patch.object(app.requests, "post", side_effect=AssertionError("不应调用外部服务"))
        guard.start()
        self.addCleanup(guard.stop)
        self.a = app.app.test_client()
        self.b = app.app.test_client()
        self.auth = dict(name=secrets.token_hex(8), password=secrets.token_urlsafe(24))

    def create(self, client):
        res = client.post("/api/profile", json=dict(self.auth, action="create"))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json["unlocked"])

    def test_auth_lock_storage(self):
        self.assertEqual(self.a.get("/api/records").status_code, 401)
        self.create(self.a)
        batch = [record("2024-03-06", "34.9123"), record("2024-05-01", "30")]
        res = self.a.post("/api/records", json={"records": batch})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.a.get("/api/records").json["records"], [])
        saved = self.a.post("/api/records", json={"confirmed": True, "records": batch})
        self.assertEqual(saved.json["saved"], 2)
        raw = self.path.read_bytes()
        for value in (self.auth["name"], self.auth["password"], "2024-03-06", "34.9123"):
            self.assertNotIn(value.encode(), raw)
        rows = self.a.get("/api/records").json["records"]
        self.assertEqual([r["value"] for r in rows], ["30", "34.9123"])
        self.a.post("/api/profile", json={"action": "lock"})
        self.assertEqual(self.a.get("/api/records").status_code, 401)
        self.assertEqual(self.a.post("/api/profile", json=dict(self.auth, action="unlock",
                                                                password=secrets.token_hex(12))).status_code, 401)
        self.assertTrue(self.a.post("/api/profile", json=dict(self.auth, action="unlock")).json["unlocked"])
        self.assertEqual(self.a.get("/api/records").json["records"], rows)
        rid = rows[0]["id"]
        edit = self.a.put("/api/records/" + rid, json={"confirmed": True, "record": record("2024-04-30", "31")})
        self.assertEqual(edit.status_code, 200)
        draft = self.a.post("/api/records/draft", json={"ids": [r["id"] for r in rows]}).json["draft"]
        self.assertIn("31 U/L", draft)
        self.assertNotIn("2024", draft)
        self.assertEqual(self.a.delete("/api/records/" + rid, json={}).status_code, 400)
        self.a.delete("/api/records/" + rid, json={"confirmed": True})
        self.assertEqual(len(self.a.get("/api/records").json["records"]), 1)

    def test_stale_view_rejected_after_rotation(self):
        self.create(self.a)
        first = self.a.post("/api/profile", json=dict(self.auth, action="unlock")).headers["X-Health-View"]
        headers = {"X-Health-View": first}
        self.assertEqual(self.a.get("/api/records", headers=headers).status_code, 200)
        self.a.post("/api/profile", json={"action": "lock"})
        self.auth["name"] = secrets.token_hex(8)
        self.create(self.a)
        saved = self.a.post("/api/records", headers=headers, json={
            "confirmed": True, "records": [record("2024-03-01", "35")]})
        self.assertEqual(saved.status_code, 409)
        self.assertTrue(saved.json["stale"])
        self.assertFalse(self.a.get("/api/records").json["records"])
        self.assertEqual(self.a.post("/api/records/draft", data={"view": first}).status_code, 409)
        self.assertEqual(self.a.post("/api/chat", json={"message": "旧草稿"}, headers=headers).status_code, 409)
        self.assertEqual(self.a.post("/api/profile", headers={"Origin": "https://example.invalid"},
                                     json={"action": "lock"}).status_code, 403)
        self.assertTrue(self.a.get("/api/profile").json["unlocked"])

    def test_tampered_record_is_not_displayed(self):
        self.create(self.a)
        self.a.post("/api/records", json={"confirmed": True, "records": [record("2024-03-01", "35")]})
        db = sqlite3.connect(self.path)
        try:
            with db:
                db.execute("UPDATE records SET value = zeroblob(length(value))")
        finally:
            db.close()
        response = self.a.get("/api/records")
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("records", response.json)

    def test_draft_rejects_unrelated_records(self):
        self.create(self.a)
        record_a = record("2024-01-02", "31")
        batch = [record_a, dict(record_a, value="30"), dict(record_a, code="AST", date="2024-02-01")]
        self.a.post("/api/records", json={"confirmed": True, "records": batch})
        rows = self.a.get("/api/records").json["records"]
        for a, b in [(0, 1), (1, 2), (1, 1)]:
            ids = [rows[a]["id"], rows[b]["id"]]
            self.assertEqual(self.a.post("/api/records/draft", json={"ids": ids}).status_code, 400)

    def test_session_expiry(self):
        self.create(self.a)
        with patch("profiles.time.monotonic", return_value=10**12):
            self.assertEqual(self.a.get("/api/records").status_code, 401)
        self.assertTrue(self.a.post("/api/profile", json=dict(self.auth, action="unlock")).json["unlocked"])

    def test_separate_accounts(self):
        self.create(self.a)
        self.a.post("/api/records", json={"confirmed": True, "records": [record("2024-03-01", "35")]})
        rid = self.a.get("/api/records").json["records"][0]["id"]
        self.auth["name"] = secrets.token_hex(8)
        self.create(self.b)
        self.assertEqual(self.b.get("/api/records").json["records"], [])
        self.assertEqual(self.b.delete("/api/records/" + rid, json={"confirmed": True}).status_code, 404)
        self.assertEqual(len(self.a.get("/api/records").json["records"]), 1)

    def test_separate_chats_and_plans(self):
        with patch.object(app, "call_deepseek_api", return_value="示例"):
            self.a.post("/api/chat", json={"message": "A", "session_id": "same"})
            self.b.post("/api/chat", json={"message": "B", "session_id": "same"})
        self.b.post("/api/clear", json={"session_id": "same"})
        self.assertEqual(self.a.get("/api/history?session_id=same").json["history"][0]["content"], "A")
        self.a.post("/api/medication/plans", json={"plan": {"name": "虚构示例"}})
        self.assertFalse(self.b.get("/api/medication/plans").json["plans"])

    def test_mobile_session_rotation(self):
        c = app.app.test_client(use_cookies=False)
        headers = {"X-Health-Client": "mini"}
        first = c.get("/api/profile", headers=headers).headers["X-Health-Session"]
        headers["X-Health-Session"] = first
        res = c.post("/api/profile", headers=headers, json=dict(self.auth, action="create"))
        new = res.headers["X-Health-Session"]
        self.assertNotEqual(first, new)
        self.assertEqual(c.get("/api/records", headers=headers).status_code, 401)
        headers["X-Health-Session"] = new
        self.assertEqual(c.get("/api/records", headers=headers).status_code, 200)

    def test_atomic_review_and_validation(self):
        self.create(self.a)
        good = record("2024-03-01", "34")
        for invalid in (dict(good, code="??"), dict(good, date="2024-02-31"),
                        dict(good, unit="kg"), dict(good, value="3..5"), dict(good, date="2100-01-01")):
            res = self.a.post("/api/records", json={"records": [good, invalid], "confirmed": True})
            self.assertEqual(res.status_code, 400)
        self.assertFalse(self.a.get("/api/records").json["records"])

    def test_report_preview_is_ephemeral(self):
        samples = "姓名已省略\nALT 35 U/L 7-40\nGLU 5.6 mmol/L 3.9-6.1\nTSH 2.4 mIU/L"
        res = self.a.post("/api/report/preview", json={"text": samples}).json
        self.assertEqual(res["skipped"], [1])
        self.assertEqual([r["value"] for r in res["rows"]], ["35", "5.6", "2.4"])
        self.assertEqual(res["rows"][1]["reference"], "3.9-6.1")
        self.assertFalse(self.path.exists())
        bad = "ALT 7-40 U/L\nALT AST 32 U/L\nGLU 5..6 mmol/L\nTSH <0.1 mIU/L\nALT 33 kg"
        self.assertEqual(report_drafts(bad)["rows"], [])
