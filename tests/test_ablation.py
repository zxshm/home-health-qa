"""不联网核对预设题组、计分规则、开关还原与消融报告内部一致性。"""
import hashlib
import re
import sys
import unicodedata
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ablation as study
import ablation_model as model
from ablation_extra import fill_tail, read_study, recombine, split_query


class AblationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = read_study()
        cls.extra = read_study("extra", "EXTRA")
        cls.cases = cls.results["cases"]

    def test_groups_are_separate(self):
        normal = [re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", row["query"]).casefold()) for row in self.cases]
        self.assertEqual(len(normal), 344)
        self.assertEqual(len(set(normal)), len(normal))
        items = [r for r in self.cases if r["dataset"] == "挑战"]
        self.assertEqual(Counter(r["group"] for r in items), {"判断":26, "口语":26, "双主题":26, "超范围":52})
        self.assertEqual(Counter(r["truth"] for r in items if "truth" in r), {"对":13,"错":13})
        for i in range(1, 27):
            group = [r for r in items if r["topic"] == i]
            self.assertEqual(sorted(len(r["targets"]) for r in group), [0,0,1,1,2])
            pair = next(r for r in group if len(r["targets"]) == 2)
            self.assertEqual(pair["targets"], [i, (i-1+7) % 26 + 1])

    def test_paired_scoring(self):
        one, two, none = ({"targets": t} for t in ([1], [1,2], []))
        self.assertFalse(study.success(one, [3,1]))
        self.assertTrue(study.success(two, [2,4,1]))
        self.assertFalse(study.success(two, [2,4,5,1]))
        self.assertTrue(study.success(none, []))
        self.assertFalse(study.success(none, [3]))
        counts = study.summarise([one, one, two, none], [[1],[2],[1],[]], [[2],[1],[1,2],[3]])
        self.assertEqual((counts["首条"]["win"], counts["首条"]["loss"]), (1,1))
        self.assertEqual(counts["多主题"]["win"], 1)
        self.assertEqual(counts["留空"]["loss"], 1)

    def test_switches_restore_on_failure(self):
        svc = study.rag.RAGService(public_only=True)
        self.addCleanup(svc.db.close)
        svc.index = object()
        original = (svc.index, study.rag.rerank, study.evidence.supported, study.rag.expanded_query)
        with self.assertRaisesRegex(RuntimeError, "模拟中断"):
            with study.variant(svc, study.RAW):
                self.assertIsNone(svc.index)
                self.assertIs(study.rag.rerank, study.only_filter)
                raise RuntimeError("模拟中断")
        self.assertEqual(original, (svc.index, study.rag.rerank, study.evidence.supported, study.rag.expanded_query))

    def test_configurations_and_deleted_targets(self):
        hits = self.results["hits"]
        self.assertEqual(set(hits), set(study.CONFIGS))
        self.assertEqual(len(hits), 21)
        for batch in hits.values():
            self.assertEqual(len(batch), len(self.cases))
            self.assertTrue(all(len(group) == len(set(group)) <= 3 and all(1 <= n <= 26 for n in group)
                                for group in batch))
        self.assertEqual(self.extra["sha256"], self.results["sha256"])
        for key in (study.FULL, study.LIGHT):
            for row, gone in zip(self.cases, self.extra["missing"][key], strict=True):
                if len(row["targets"]) == 1:
                    self.assertIsInstance(gone, list)
                    self.assertNotIn(row["targets"][0], gone)
                else:
                    self.assertIsNone(gone)
        expected = [fill_tail(whole, raw) for whole, raw in zip(hits[study.FULL], hits["B11"], strict=True)]
        self.assertEqual(self.extra["filled"], expected)

    def test_candidate_path(self):
        stages = self.extra["stages"]
        self.assertEqual(len(stages), len(self.cases))
        self.assertEqual(len(self.extra["abstracts"]), len(self.results["titles"]))
        for phase, config in (("fused", "B3"), ("eligible", "B11"), ("ordered", study.FULL)):
            self.assertEqual([s[phase][:3] for s in stages], self.results["hits"][config])
        for stage in stages:
            self.assertEqual([n for n in stage["fused"] if n in stage["eligible"]], stage["eligible"])
            self.assertTrue(set(stage["ordered"]) <= set(stage["eligible"]))
            for ids in stage.values():
                self.assertEqual(len(ids), len(set(ids)))
                self.assertTrue(all(1 <= t <= len(self.results["titles"]) for t in ids))

    def test_split_preserves_fixed_budget(self):
        calls = []
        def retrieve(query):
            calls.append(query)
            return {"甲": [7, 9], "乙": [8, 10]}[query]

        self.assertEqual(split_query("甲，乙", [], retrieve), [])
        self.assertEqual(split_query("甲", [1, 3], retrieve), [1, 3])
        self.assertEqual(calls, [])
        self.assertEqual(split_query("甲，乙", [1, 2, 3], retrieve), [1, 7, 8])
        self.assertEqual(split_query("甲,乙", [7, 2, 3], retrieve), [7, 8, 2])
        self.assertEqual(calls, ["甲", "乙", "甲", "乙"])
        for whole, split in zip(self.results["hits"][study.FULL], self.extra["split"], strict=True):
            self.assertEqual(whole[:1], split[:1])
            self.assertEqual(len(split), len(set(split)))
            self.assertLessEqual(len(split), 3)

    def test_recombined_pairs(self):
        batch = self.extra["recombined"]
        pairs = recombine(self.cases)
        self.assertEqual(len(pairs), 26 * 24)
        self.assertEqual(batch["pairs"], [[r["left"], r["right"]] for r in pairs])
        queries = {r["query"] for r in pairs}
        self.assertEqual(len(queries), len(pairs))
        self.assertTrue(queries.isdisjoint(r["query"] for r in self.cases))
        self.assertTrue(all(len(set(r["targets"])) == 2 for r in pairs))
        self.assertEqual(set(batch["hits"]), {"B3", "B11", "B14", "B15", "split"})
        for results in batch["hits"].values():
            self.assertEqual(len(results), len(pairs))
            self.assertTrue(all(len(seq) == len(set(seq)) <= 3 and all(1 <= n <= 26 for n in seq)
                                for seq in results))
        self.assertEqual(batch["extraCalls"], 2 * sum(bool(h) for h in batch["hits"][study.FULL]))

    def test_factorial_effects(self):
        # 只有打开向量才能命中第一题。第二题在两项同时开启时丢失。
        rows = [dict(dataset="挑战", targets=[1]), dict(dataset="挑战", targets=[2]),
                dict(dataset="挑战", targets=[]), dict(dataset="回归", targets=[2])]
        hits = {f"B{k}": [[1] if k & 1 else [], [] if k & 5 == 5 else [2], [2] if k & 4 else [], []]
                for k in range(16)}
        effects = study.factorial_effects(rows, hits, "挑战", 1)
        self.assertEqual(effects["向量"], (0.5, 0, 1))
        self.assertEqual(effects["医学重排"], (-0.5, -1, 0))
        self.assertEqual(effects["查询扩展"], (0, 0, 0))
        self.assertEqual(effects["限定筛选"], (0, 0, 0))

    def test_response_classification(self):
        self.assertEqual(model.classify("对[1]", []), ("编号无效", None))
        self.assertEqual(model.classify("错【2】", [7,12]), ("错", 12))
        self.assertEqual(model.classify("足够", [1], True), ("未解析", None))
        self.assertEqual(model.classify("不足", [1], True), ("不足", None))
        self.assertEqual(model.classify("否", [1], True, True), ("不足", None))
        self.assertEqual(model.classify("对[1]", [1], False, True), ("未解析", None))
        self.assertEqual(model.classify("请求失败", [1], True, True), ("请求失败", None))

    def test_model_trials_match_actual_candidates(self):
        for file, var, prompt in (("model", "MODEL_STUDY", model.FORMAT + model.GATE),
                                  ("plain", "PLAIN_STUDY", model.PLAIN + model.PLAIN_GATE)):
            run = read_study(file, var)
            self.assertEqual(run["sha256"], self.results["sha256"])
            self.assertEqual(run["promptHash"], hashlib.sha256(prompt.encode()).hexdigest())
            self.assertEqual(set(run["trials"]), {*model.QUESTIONS, "gate"})
            for config, trials in run["trials"].items():
                self.assertEqual(len(trials), 104 if config == "gate" else 26)
                self.assertEqual(len({t["i"] for t in trials}), len(trials))
                for t in trials:
                    row = self.cases[t["i"]]
                    self.assertEqual(row["dataset"], "挑战")
                    self.assertIn(row["group"], ("判断","口语","超范围") if config == "gate" else ("判断",))
                    k = study.FULL if config == "gate" else config
                    self.assertEqual(t["refs"], [] if k == "none" else self.results["hits"][k][t["i"]])
                    if t["cited"] is not None:
                        self.assertIn(t["cited"], t["refs"])
