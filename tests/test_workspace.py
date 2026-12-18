"""会话级模型、周报及停止任务的回归验证。所有外部响应均为测试数据。"""

import json
import os
import secrets
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, ENABLE_RAG="public", ENABLE_OCR="0", LLM_BASE_URL=""):
    import app
    import connections


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (
            patch.dict(app.app.config, TESTING=True, HEALTH_DB=tmp.name + "/test.db"),
            patch.object(app, "BASE_URL", "https://example.invalid/v1"),
            patch.object(app, "MODEL_ID", "default"),
            patch.object(app, "API_KEY", "fake-default"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.view(self.c.get("/"))
        self.data = dict(
            action="apply",
            url="http://127.0.0.1:11434/v1/chat/completions",
            key="fake-custom",
            name="other",
            confirmed=True,
        )

    def view(self, response):
        self.assertEqual(response.status_code, 200)
        self.c.environ_base["HTTP_X_HEALTH_VIEW"] = response.headers["X-Health-View"]

    def create(self):
        self.view(
            self.c.post(
                "/api/profile",
                json=dict(action="create", name="样例档案", password=secrets.token_hex(12)),
            )
        )

    def apply(self):
        with patch.object(connections, "probe", return_value=""):
            self.view(self.c.post("/api/connection", json=self.data))

    def test_scope_key_and_reset(self):
        other = app.app.test_client()
        self.apply()
        self.assertEqual(self.c.get("/api/health").json["model"], "other")
        self.assertEqual(other.get("/api/health").json["model"], "default")
        response = self.c.get("/api/connection")
        self.assertNotIn(b"fake-", response.data)
        self.assertEqual(response.json["url"], "http://127.0.0.1:11434/v1")
        self.create()
        self.assertEqual(self.c.get("/api/health").json["model"], "other")
        self.view(self.c.post("/api/profile", json={"action": "lock"}))
        self.assertEqual(self.c.get("/api/health").json["model"], "default")

    def test_provider_consent(self):
        self.create()
        body = dict(mode="private", learn=True, follow=True, confirmed=True)
        self.c.post("/api/personal/settings", json=body)
        self.apply()
        self.assertEqual(self.c.get("/api/personal/settings").json["mode"], "local")
        self.c.post("/api/personal/settings", json=body)
        self.view(self.c.post("/api/connection", json=dict(action="reset", confirmed=True)))
        self.assertEqual(self.c.get("/api/personal/settings").json["mode"], "local")

    def test_reject_unsafe(self):
        with patch.object(connections, "probe") as probe:
            for url in [
                "http://other.example/v1",
                "https://169.254.169.254/v1",
                "https://192.168.1.4/v1",
                "https://key@localhost/v1",
                "http://127.0.0.1:5001/v1?k=a",
                "file:///x",
            ]:
                self.assertEqual(
                    self.c.post("/api/connection", json=dict(self.data, url=url)).status_code, 400
                )
            self.assertEqual(
                self.c.post(
                    "/api/connection", json=self.data, environ_overrides={"REMOTE_ADDR": "192.168.1.5"}
                ).status_code,
                403,
            )
            self.assertEqual(
                app.app.test_client().post("/api/connection", json=self.data).status_code, 403
            )
            probe.assert_not_called()

    def test_probe_failure_and_no_fallback_credentials(self):
        with patch.object(connections.requests.Session, "post") as post:
            r = post.return_value.__enter__.return_value
            r.status_code = 401
            res = self.c.post("/api/connection", json=dict(self.data, key=""))
            self.assertEqual(res.status_code, 502)
            self.assertNotIn("Authorization", post.call_args.kwargs["headers"])
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            r.status_code = 200
            r.iter_content.return_value = [b'{"choices":[{"message":{"content":"ok"}}]}']
            self.assertEqual(self.c.post("/api/connection", json=self.data).status_code, 502)
            self.assertEqual(self.c.get("/api/health").json["model"], "default")
            call = dict(
                id="abc", type="function", function=dict(name="check_connection", arguments="{}")
            )
            r.iter_content.return_value = [
                json.dumps(dict(choices=[dict(message=dict(tool_calls=[call]))])).encode()
            ]
            self.view(self.c.post("/api/connection", json=self.data))
            self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer fake-custom")
            self.assertEqual(self.c.get("/api/health").json["model"], "other")

    def test_weekly_one_time_and_restricted(self):
        self.create()
        records = [
            dict(code="SLEEP", date=str(date.today() - timedelta(days=i)), unit="小时", value=str(v))
            for i, v in [(0, 5), (0, 7), (2, 6), (8, 7), (9, 7)]
        ]
        self.assertEqual(
            self.c.post("/api/records", json=dict(confirmed=True, records=records)).status_code, 200
        )
        q = dict(question="请生成我的健康周报", assistant=True, mode="temporary")

        def ask(**more):
            return self.c.post("/api/personal/chat", json=dict(q, **more)).json

        with patch.object(app, "model_post", side_effect=AssertionError("周报不应联网")):
            self.assertFalse(ask()["charts"])
            result = ask(local_week=True)
            self.assertIn("少 1 小时", result["answer"])
            self.assertEqual(result["charts"][0]["series"][0]["recent"], dict(average=6, count=2))
            self.assertFalse(ask(session_id=result["session_id"])["charts"])
            self.assertFalse(ask(local_week=True, scope=["plan"])["charts"])
            self.assertEqual(
                ask(question="健康周报，我现在胸痛呼吸困难", local_week=True)["mode"], "紧急提示"
            )

    def test_cancel(self):
        def fake(*args):
            response = self.c.delete("/api/personal/progress/test-request")
            self.assertTrue(response.json["success"])
            return dict(content="已完成")

        with patch.dict(app.app.config, PERSONAL_MODEL=lambda: fake):
            r = self.c.post(
                "/api/personal/chat",
                json=dict(
                    question="睡眠日记要怎么写？",
                    assistant=True,
                    request_id="test-request",
                    mode="temporary",
                ),
            )
        self.assertEqual(r.status_code, 409)
        self.assertIn("已停止", r.json["error"])
        self.assertEqual(self.c.delete("/api/personal/progress/test-request").status_code, 409)
