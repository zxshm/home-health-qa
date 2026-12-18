"""智能体演示的工具边界回归。只使用合成记录和离线响应。"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, {"ENABLE_RAG": "public", "ENABLE_OCR": "0", "LLM_API_KEY": "",
                             "LLM_BASE_URL": "http://127.0.0.1:8000/v1", "LLM_MODEL": "test"}):
    import agent_demo as demo


def call(name, **args):
    return {"tool_calls": [{"type": "function", "id": name,
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.model = self.enterContext(patch.object(demo.backend, "agent_completion"))
        self.read = self.enterContext(patch.object(demo, "latest"))
        self.read.return_value = [dict(date="2025-04-01", value="6.8", unit="%"),
                                  dict(date="2025-07-01", value="6.1", unit="%")]
        self.lookup = call("get_recent_records", code="HBA1C")
        self.compare = call("compare_measurements", previous_code="HBA1C", current_code="HBA1C",
                            previous=6.8, current=6.1, previous_unit="%", current_unit="%")
        self.search = call("search_knowledge", query="糖化血红蛋白反映多长时间的血糖")

    def run_steps(self, code="HBA1C"):
        return list(demo.run_task("最近两次糖化血红蛋白变化多少？反映多久的血糖？", code, lambda: True))

    def test_three_tools_and_minimum_disclosure(self):
        self.model.side_effect = [self.lookup, self.compare, self.search, {"content": '{"source":1}'}]
        events = self.run_steps()
        self.assertEqual([e["tool"] for e in events if e["event"] == "result"],
                         ["get_recent_records", "compare_measurements", "search_knowledge"])
        self.assertIn("下降 0.7 个百分点", events[-1]["comparison"])
        self.assertIn("糖化血红蛋白", events[-1]["citation"]["question"])
        self.assertNotIn("2025-", str(self.model.call_args.args[0]))
        self.read.assert_called_once_with("HBA1C")

    def test_query_only(self):
        self.model.side_effect = [self.search, {"content": '{"source":1}'}]
        events = self.run_steps(None)
        self.assertEqual(events[-1]["source"], 1)
        self.read.assert_not_called()
        self.assertEqual([t["function"]["name"] for t in self.model.call_args_list[0].args[1]],
                         ["search_knowledge"])

    def test_unapproved_record_query(self):
        for scope in [None, "ALT"]:
            self.model.return_value = self.lookup
            with self.assertRaises(ValueError):
                self.run_steps(scope)
        self.read.assert_not_called()

    def test_cannot_invent_readings_or_references(self):
        for reply in (self.compare, {"content": '{"source":1}'}, {"content": '{"source":true}'}):
            self.model.return_value = reply
            with self.assertRaises(ValueError):
                self.run_steps()
        self.read.assert_not_called()

    def test_session_revoked(self):
        self.model.return_value = self.lookup
        checks = iter([True, False])
        with self.assertRaises(ValueError):
            list(demo.run_task("查询记录", "HBA1C", lambda: next(checks)))
        self.read.assert_not_called()
