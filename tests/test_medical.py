"""私人健康助手的公开索引、检索隐私和证据绑定回归。"""

import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
import advisor
import literature
import medical_review
from consult_skills import Agent
from medical_index import medical_index, MedicalIndex, documents
from rag_service import RAGService

WHITE = "你觉得20多岁头发白一般在基因上是什么原因"


def new_agent(query=WHITE, search=medical_index.search, web=True, background=False):
    r = advisor.Research(query, query, set(), list, list, search, Mock(), lambda: None, lambda _: None)
    r.allow_literature = web
    return Agent(r, [], {}, None, {}, background=background)


class MedicalTests(unittest.TestCase):
    def test_attachment_measurement_tool(self):
        a=new_agent("解读检验单")
        a.r.attachment_facts=["糖化血红蛋白 6.2 %"]
        for name in ("observe","recall"):
            result=a.measurement(name,{"code":"HBA1C"})
            self.assertEqual(result,a.r.attachment_facts)
            self.assertFalse(a.results)

    def test_followup_evidence_requires_tool(self):
        a=new_agent("这个结论适用于我吗")
        a.history=["上轮提问"]
        ref=dict(question="主题",answer="上轮公开原文",url="https://example.org")
        a.state["evidence"]=dict(question=a.history[0],refs=[ref])
        self.assertNotIn("上轮公开原文",str(a.r.messages))
        a.dialog("recall_dialog",{"turn":"1"})
        self.assertEqual(a.r.refs,[ref])

    def test_original_false_positive(self):
        old = RAGService(public_only=True)
        self.addCleanup(old.db.close)
        self.assertFalse(old.search(WHITE))
        for q in (WHITE, "少白头跟遗传有关系吗", "白发遗传机制"):
            refs = new_agent(q).r.run("search_knowledge")
            self.assertTrue(any("IRF4" in d["answer"] for d in refs))
            self.assertNotIn("血糖", str(refs))

    def test_index_without_model(self):
        store = MedicalIndex(dense=False)
        self.addCleanup(store.db.close)
        self.assertEqual(store.count, len(documents()))
        for doc in documents():
            self.assertEqual(store.search(doc["question"], 1)[0]["question"], doc["question"])
        self.assertFalse(store.search("一般是什么原因"))
        self.assertFalse(store.search("孕妇的BMI正常标准是多少"))
        self.assertIn(
            "袖带", store.search("自己拿袖带量，上面那个数一会高一会低，怎么量才准？")[0]["question"]
        )

    def test_no_history_needed(self):
        agent = new_agent()
        with patch("advisor.matches", side_effect=AssertionError):
            agent.r.run("search_knowledge")
        self.assertEqual(agent.output("对话", "测试")["references"], [])
        self.assertTrue(agent.r.refs)
        self.assertFalse(agent.r.facts)

    def test_only_relevant_source(self):
        a = new_agent()
        a.r.run("search_knowledge")
        a.r.refs.insert(0, dict(question="血糖", answer="空腹检测。", source="测试", url=""))
        n = next(i for i, r in enumerate(a.r.refs, 1) if "IRF4" in r["answer"])
        a.r.model.side_effect = [
            {"content": "研究发现 IRF4 中 rs12203592 与白发相关。不能判断个人情况。"},
            {"content": json.dumps({"items": [[1, "S", n, 1], [2, "L", 0]]})},
        ]
        result = a.finish("finish_research", {})
        self.assertEqual(len(result["references"]), 1)
        source = result["references"][0]
        self.assertIn("IRF4", source["support"][0]["passage"])
        self.assertNotIn("血糖", str(result))

    def test_explain_when_empty(self):
        a = new_agent("为什么会起鸡皮疙瘩", search=lambda *args, **kwargs: [])
        a.r.run("search_knowledge")
        a.r.model.side_effect = [
            {"content": "立毛肌收缩会让毛发竖起。"},
            {"content": '{"items":[[1,"B",0]]}'},
        ]
        r = a.finish("finish_research", {})
        self.assertEqual(r["background_claims"], ["立毛肌收缩会让毛发竖起"])
        self.assertFalse(r["references"])

    def test_no_forged_source_or_empty_claim(self):
        ref = [dict(answer="原文中没有此结论。")]
        for row in (
            [1, "S", 2, 1],
            [1, "S", 1, 2],
            [1, "S", 1],
            [1, "B", 1],
            [1, "S", True, 1],
            [1, "S", 1, False],
        ):
            with self.assertRaises(ValueError):
                medical_review.match(["错误"], ref, json.dumps(dict(items=[row])), False)
        for label in ("C", "U", "F", "B", "S"):
            row = [1, label, 0] if label != "S" else [1, label, 1, 1]
            valid, background, invalid = medical_review.match(
                ["IRF4 中 rs999 变异"], ref, json.dumps(dict(items=[row])), False
            )
            self.assertEqual((valid, background, invalid), ([], [], [1]))

    def test_partial_drafts_keep_all_verified_local_sources(self):
        a = new_agent()
        a.r.run("search_knowledge")
        a.r.refs.insert(0, dict(question="空腹血糖", answer="无关材料", source="测试", url=""))
        a.r.model.side_effect = [
            {"content": "研究结论。未核实。"},
            {"content": '{"items":[[1,"S",2,1],[2,"U",0]]}'},
            {"content": "另一条结论。未核实。"},
            {"content": '{"items":[[1,"S",3,1],[2,"U",0]]}'},
        ]
        r = a.finish("finish_research", {})
        self.assertEqual(r["mode"], "资料摘要")
        self.assertIn("IRF4", r["answer"])
        self.assertIn("毛囊", r["answer"])
        self.assertNotIn("无关材料", str(r))
        self.assertEqual(len(r["references"]), 2)

    def test_incomplete_external_draft(self):
        a = new_agent()
        a.r.searched = True
        a.r.refs = [dict(question="Paper", section="PMID 1234", source="PubMed",
                         url="https://pubmed.ncbi.nlm.nih.gov/1234/", answer="Evidence here. Other context.")]
        a.r.model.side_effect = [
            {"content": "相关结论。未获支持的推断。"},
            {"content": '{"items":[[1,"S",1,1],[2,"U",0]]}'},
            TimeoutError(),
        ]
        r = a.finish("finish_research", {})
        self.assertEqual(r["mode"], "文献片段")
        self.assertIn("Evidence here.", r["answer"])
        self.assertNotIn("Other context", r["answer"])
        self.assertNotIn("未获支持的推断", str(r))
        self.assertNotIn("support", r["references"][0])

    def test_reviewer_fails_closed(self):
        a = new_agent()
        a.r.run("search_knowledge")
        a.r.model.side_effect = [{"content": "这句并无依据。"}, {"content": "{}"}] * 2
        result = a.finish("finish_research", {})
        self.assertFalse(result["references"])
        self.assertNotIn("这句", result["answer"])

    @patch.dict(os.environ, MEDICAL_LITERATURE="1")
    def test_literature_permissions(self):
        a = new_agent()
        self.assertNotIn("search_pubmed", a.catalog())
        a.calls.append("search_knowledge")
        a.r.run("search_knowledge")
        self.assertIn("search_pubmed", a.catalog())
        self.assertNotIn("read_abstract", a.catalog())
        self.assertNotIn("respond", a.catalog())
        for agent in (new_agent(web=False), new_agent(background=True)):
            agent.calls.append("search_knowledge")
            self.assertNotIn("search_pubmed", agent.catalog())
        with patch.dict(os.environ, MEDICAL_LITERATURE="0"):
            self.assertNotIn("search_pubmed", a.catalog())

    def test_privacy(self):
        with patch("literature.requests.get") as get:
            for term in (
                "张三 血压",
                "phone 13000000000",
                "name@example.test",
                "qzexample sleep",
                "hair OR melanin",
                "10.1.2.3 genetics",
                "hair hair",
                "https://example.org/foo",
            ):
                with self.assertRaises(ValueError):
                    literature.search(term, 5)
            get.assert_not_called()

    @patch.dict(os.environ, MEDICAL_LITERATURE="1")
    def test_external_read(self):
        a = new_agent()
        row = dict(
            source="MED",
            pmid="1234",
            title="A paper",
            abstractText="General medical fact. " * 8,
            journalInfo={"journal": {"title": "Journal"}},
            pubYear="2024",
        )
        body = {
            "resultList": {
                "result": [
                    row,
                    dict(row, pmid="1235", isRetracted="Y"),
                    dict(row, pmid="1236", title="Retracted article"),
                    dict(row, pmid="../123"),
                ]
            }
        }
        with patch("literature.requests.get") as get:
            response = get.return_value.__enter__.return_value
            response.status_code = 200
            response.iter_content.return_value = [json.dumps(body).encode()]
            result = a.papers("search_pubmed", {"terms": "hair genetics"})
            self.assertEqual(list(result), ["1234"])
            self.assertNotIn(WHITE, str(get.call_args))
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            self.assertFalse(a.r.refs)
            self.assertEqual(
                a.catalog()["read_abstract"]["function"]["parameters"]["properties"]["pmid"]["enum"], ["1234"]
            )
            a.abstract("read_abstract", {"pmid": "1234"})
            self.assertEqual(a.r.refs[0]["url"], "https://pubmed.ncbi.nlm.nih.gov/1234/")
            self.assertIn("Journal", a.r.refs[0]["source"])
            self.assertNotIn("read_abstract", a.catalog())
            get.assert_called_once()

    @patch.dict(os.environ, MEDICAL_LITERATURE="1")
    def test_transient_failure_retry(self):
        with patch("literature.fetch", side_effect=[literature.requests.Timeout(), {}]) as fetch:
            self.assertEqual(literature.search("hair genetics", 12), {})
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(fetch.call_args_list[0].args[0], fetch.call_args_list[1].args[0])
        with patch("literature.fetch", side_effect=ValueError) as fetch:
            with self.assertRaises(ValueError):
                literature.search("hair genetics", 12)
            fetch.assert_called_once()

    def test_external_timeout(self):
        a = new_agent()
        with patch("literature.search", side_effect=TimeoutError):
            self.assertIn("失败", a.papers("search_pubmed", dict(terms="hair genetics")))
        self.assertFalse(a.r.refs)
        self.assertNotIn("read_abstract", a.catalog())
