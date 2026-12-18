"""用独立口语问题检查日常咨询的资料选择、权限和风险分流。"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
with patch.dict(os.environ, ENABLE_RAG="public", ENABLE_OCR="0", LLM_BASE_URL=""):
    from consultation import consult
    from daily import DAILY, matches
    from rag_service import search_knowledge_base


CASES = [
    ("我经常头疼，有必要记什么吗？", "反复头疼"),
    ("我最近睡觉打呼噜，有时候憋醒，需要看医生吗？", "打鼾"),
    ("我夜里经常睡不着", "入睡困难"),
    ("最近总觉得累，没精神", "持续疲劳"),
    ("我上课经常犯困，怎么回事？", "白天经常犯困"),
    ("换季后我这两天老是鼻塞、打喷嚏，怎么办？", "换季"),
    ("普通感冒了，在家要怎么照顾自己", "普通感冒"),
    ("我经常干咳，多久该看医生？", "咳嗽"),
    ("这两天嗓子疼，吃东西不舒服", "嗓子疼"),
    ("天气热，尿量减少是不是脱水了", "脱水"),
    ("昨晚开始拉肚子，能不能喝水", "腹泻"),
    ("我这段时间排便困难", "便秘"),
    ("为什么吃完饭就反酸", "饭后反酸"),
    ("腰疼得不想起床，能一直躺着吗", "腰背"),
    ("盯屏幕太久，脖子疼", "颈部"),
    ("起身时有点头晕怎么办", "站起来"),
    ("最近总是心慌", "心悸"),
    ("偏头痛会怕光吗", "偏头痛"),
    ("最近总是饭后胃胀", "消化不良"),
    ("成年人发烧了要怎么护理", "成人发烧"),
    ("临近考试压力很大", "压力"),
    ("爬楼梯膝盖疼", "膝盖痛"),
    ("我怀疑吃坏肚子了", "吃坏东西"),
    ("在家测血压要注意什么？", "在家测血压"),
    ("我睡够了也没精神怎么办", "睡了很久"),
    ("我想减脂，帮我安排一周的运动和饮食。", "减脂"),
    ("晚上喝咖啡会不会影响睡觉", "喝茶或咖啡"),
]


def reply(**fields):
    return {"tool_calls": [{"type": "function", "id": "test", "function": {
        "name": "lookup_health", "arguments": json.dumps(fields)}}]}


def ask(question, model=None, memories=None, records=None, history=(), scope=(), search=search_knowledge_base):
    return consult(question, list(history), set(scope), memories or list, records or list, [],
                   search, model, lambda: True)


class DailyTests(unittest.TestCase):
    def test_cards_and_offline_first_hit(self):
        self.assertEqual(len({x["url"] for x in DAILY}), len(DAILY))
        for item in DAILY:
            url = urlsplit(item["url"])
            self.assertEqual(url.scheme, "https")
            self.assertIn(url.hostname, ("www.nhs.uk", "www.cdc.gov", "www.nhlbi.nih.gov"))
        hits = set()
        for question, expected in CASES:
            with self.subTest(question=question):
                result = ask(question)
                title = result["references"][0]["question"]
                hits.add(title)
                self.assertIn(expected, title)
                self.assertTrue(result["followup"])
        self.assertEqual(len(hits), len(DAILY))

    def test_no_fallback_to_adult_advice(self):
        self.assertFalse(matches("没有鼻塞"))
        for q in ["宝宝发烧", "我怀孕了便秘", "3岁发热", "儿童头痛"]:
            self.assertFalse(ask(q)["references"])
        self.assertFalse(ask("嗓子疼", search=None)["references"])

    def test_no_earlier_topic_leak(self):
        captured = []
        def model(messages, specs, timeout):
            captured.append(str(messages))
            return reply(knowledge=True) if specs else {"content":"请保持上臂有支撑。"}
        result = ask("在家测血压要注意什么？", model, history=["最近经常失眠"], scope=["records"])
        self.assertNotIn("失眠", str(captured))
        self.assertNotIn("睡眠", str(result["references"]))
        later = ask("两周了", history=["最近经常失眠", "我总是咳嗽"])
        self.assertIn("咳嗽", later["references"][0]["question"])
        self.assertNotIn("入睡困难", str(later["references"]))

    def test_danger_before_tools(self):
        model, memory = Mock(), Mock()
        for q in ["我突然剧烈头痛", "我现在无法吞咽", "心慌一直没有缓解", "我忽然吐血了"]:
            self.assertIn("120", ask(q, model, memory, scope=["history"])["answer"])
        self.assertFalse(model.called or memory.called)
        self.assertNotEqual(ask("我没有吐血，只是胃反酸")["mode"], "紧急提示")
        self.assertNotEqual(ask("偶尔心慌，没有气短")["mode"], "紧急提示")

    def test_partial_selection_supplement(self):
        memory = Mock(return_value=[dict(kind="habit", date="2026-10-01", text="睡前喝咖啡"),
                                    dict(kind="history", date="2026-10-01", text="不相关病史")])
        rows = Mock(return_value=[dict(date="2026-10-01",code="SLEEP",value="5",unit="小时")])
        messages_sent = []
        def model(messages, tools, timeout):
            messages_sent.append(str(messages))
            return reply(memory=[],metrics=["SLEEP"],knowledge=True) if tools else dict(content="先记录睡眠时间。")
        result = ask("我上课经常犯困", model, memory, rows, scope=["habit","history","records"])
        self.assertIn("补查 · 个人记忆", str(result["trace"]))
        self.assertIn("模型调用 · 健康记录", str(result["trace"]))
        self.assertNotIn("睡前喝咖啡", messages_sent[0])
        self.assertIn("睡前喝咖啡", messages_sent[-1])
        self.assertNotIn("不相关病史", str(messages_sent))
        memory.assert_called_once()
        rows.assert_called_once()

    def test_bad_selection_never_reads(self):
        for bad in [reply(memory=["drug"], knowledge=True), reply(memory="habit", knowledge=True),
                    reply(memory=["habit"], metrics=["WEIGHT"], knowledge=True), reply(memory=[],knowledge=1)]:
            memory, records = Mock(), Mock()
            result = ask("上课犯困", lambda *a:bad, memory, records, scope=["habit"])
            self.assertFalse(memory.called or records.called)
            self.assertFalse(result["facts"])
            self.assertTrue(result["references"])

    def test_weekly_plan_follows_preference(self):
        memory = lambda: [dict(kind="preference",date="2026-10-01",text="晚上七点以后才有时间，不喜欢跑步")]
        result = ask("帮我安排一周的减脂计划", memories=memory, scope=["preference"])
        self.assertIn("晚上七点后",result["answer"])
        self.assertIn("散步",result["answer"])
        self.assertIn("周末",result["answer"])

    def test_ungrounded_procedure_or_frequency(self):
        for text in ["每天用生理盐水洗鼻", "建议每次运动45分钟", "每天三次热敷"]:
            model = Mock(side_effect=[reply(knowledge=True), dict(content=text)])
            result = ask("我最近老打喷嚏", model)
            self.assertEqual(result["mode"], "科普资料核对")
            self.assertNotIn(text, result["answer"])
            self.assertIn("花粉", result["answer"])

    def test_missed_restriction_and_breathing(self):
        memory = lambda: [dict(kind="preference", date="2026-10-01", text="膝盖不舒服")]
        model = Mock(return_value=reply(memory=[],knowledge=True))
        self.assertEqual(ask("我想减脂",model,memory,scope=["preference"])["mode"], "活动限制核对")
        model.assert_called_once()
        model = Mock(return_value=reply(knowledge=True))
        result = ask("打呼噜憋醒还犯困", model)
        self.assertIn("就医", result["answer"])
        self.assertEqual(result["mode"], "睡眠呼吸核对")
        model.assert_called_once()
