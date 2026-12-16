"""单进程离线消融实验。只在本进程的临时作用域中改变检索组合。"""
import argparse
import hashlib
import itertools
import json
import math
import os
import random
import statistics
import sys
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
sys.path.insert(0, str(ROOT / "compete"))
os.environ["ENABLE_RAG"] = "public"
import evidence
import health_agent
import rag_service as rag
from build_vector_index import build_index
from embedding import OnnxEncoder, REVISION
from evaluate import cases
from medical_terms import canonical_unit
from rag_store import PUBLIC, load_docs, merge_hits

# 四个可切换部件按位编码，B 表示保留关键词通道，V 表示仅向量。
VECTOR, EXPAND, RANK, FILTER = 1, 2, 4, 8
FULL, LIGHT, RAW = "B15", "B14", "B0"
CONFIGS = [f"B{i}" for i in range(16)] + ["V0", "V4", "V8", "V12", "concat"]
SEED = 20261216
LABELS = {FULL: "完整混合", LIGHT: "去掉向量", "V12": "去掉关键词",
          "B13": "去掉查询扩展", "B11": "去掉医学重排", "B7": "去掉限定筛选",
          "concat": "改为关键词优先拼接", RAW: "基础 BM25", "V0": "基础向量", "B1": "仅双路融合"}


def label(key):
    if key in LABELS:
        return LABELS[key]
    bits = int(key[1:])
    parts = ["向量" if key.startswith("V") else "双路" if bits & VECTOR else "关键词"]
    parts.extend(title for flag, title in [(EXPAND, "扩展"), (RANK, "重排"), (FILTER, "限定")] if bits & flag)
    return " + ".join(parts)


def corpus():
    docs = list(load_docs(PUBLIC))
    titles = [d["question"] for d in docs]
    if len(titles) != 26 or len(set(titles)) != len(titles):
        raise ValueError("公开语料发生变化，请先复核消融标签")
    records = []
    for dataset, name in [("回归", "retrieval"), ("挑战", "challenge")]:
        for item in cases(name):
            targets = [titles.index(title) + 1 for title in item["targets"]]
            records.append(dict(item, targets=targets, dataset=dataset))
    return docs, records


def make_service(download=False):
    svc = rag.RAGService(public_only=True)
    try:
        svc.threshold = 0.45
        svc.model = OnnxEncoder(download=download)
        svc.index = build_index(list(load_docs(PUBLIC)), svc.model)
        svc.vector_status = "混合检索"
        if svc.index.ntotal != svc.count or svc.index.d != 384:
            raise RuntimeError("向量索引与语料不匹配")
        return svc
    except Exception:
        svc.db.close()
        raise


def only_filter(query, hits, top_k):
    return [hit for hit in hits if evidence.supported(query, hit)][:top_k]


def concatenate(sparse, dense, top_k):
    # 保留两路候选和问题去重，按最先出现顺序排列，不使用融合分。
    first = merge_hits(sparse, [], top_k)
    second = merge_hits([], dense, top_k)
    priority = {}
    for hit in first + second:
        priority.setdefault(hit["question"], len(priority))
    merged = merge_hits(sparse, dense, top_k)
    return sorted(merged, key=lambda r: priority[r["question"]])


@contextmanager
def variant(service, key):
    """每次都调用实际的 RAGService.search，退出后还原所有函数和索引。"""
    if key not in CONFIGS:
        raise ValueError("未知消融配置")
    flags = 15 if key == "concat" else int(key[1:])
    dense_only = key.startswith("V")
    if (flags & VECTOR or dense_only) and service.index is None:
        raise RuntimeError("缺少向量索引")
    with ExitStack() as stack:
        def swap(obj, name, new):
            stack.enter_context(patch.object(obj, name, new))
        if dense_only:
            swap(rag, "keyword_hits", lambda *args: [])
        elif not flags & VECTOR:
            swap(service, "index", None)
        if not flags & EXPAND:
            swap(rag, "expanded_query", lambda text: text)
        if not flags & FILTER:
            swap(evidence, "supported", lambda query, hit: True)
        if not flags & RANK:
            swap(rag, "rerank", only_filter)
        if key == "concat":
            swap(rag, "merge_hits", concatenate)
        yield
        if service.vector_status != "混合检索":
            raise RuntimeError("向量查询发生回退，停止实验")


def success(case, ids):
    targets = case["targets"]
    if not targets:
        return not ids
    if len(targets) == 1:
        return ids[:1] == targets
    return set(targets) <= set(ids[:3])


def bucket(case):
    return ("留空", "首条", "多主题")[min(2, len(case["targets"]))]


def summarise(records, hits, reference):
    groups = {}
    for row, ids, ref in zip(records, hits, reference, strict=True):
        name = bucket(row)
        counts = groups.setdefault(name, Counter(n=0, passed=0, win=0, loss=0, top3=0))
        ok, current = success(row, ids), success(row, ref)
        counts.update(n=1, passed=int(ok), win=int(current and not ok), loss=int(ok and not current))
        if row["targets"]:
            counts["top3"] += int(set(row["targets"]) <= set(ids[:3]))
    return groups


def encode(search, query, title_ids, k=3):
    return [title_ids[r["question"]] for r in search(query, k)]


def compare(svc, rows, ids):
    results = {}
    for key in CONFIGS:
        with variant(svc, key):
            results[key] = [encode(svc.search, x["query"], ids) for x in rows]
    for name in ("回归", "挑战"):
        subset = [i for i, row in enumerate(rows) if row["dataset"] == name]
        select = lambda seq: [seq[i] for i in subset]
        print(name, "首条 / 单题前三 / 双主题完整 / 正确留空；括号内为完整配置的新增通过与新增失败")
        for key in list(LABELS) + [x for x in CONFIGS if x not in LABELS]:
            counts = summarise(select(rows), select(results[key]), select(results[FULL]))
            print(f"{key:6}", counts["首条"]["passed"], counts["首条"]["top3"],
                  counts["多主题"]["passed"], counts["留空"]["passed"],
                  [(counts[t]["win"], counts[t]["loss"]) for t in ("首条", "多主题", "留空")], label(key))
    return results


def factorial_effects(rows, hits, dataset, targets):
    """每次固定另外三项，计算打开当前部件后多通过的题数。"""
    selected = [i for i, r in enumerate(rows) if r["dataset"] == dataset and len(r["targets"]) == targets]
    counts = [sum(success(rows[i], hits[f"B{key}"][i]) for i in selected) for key in range(16)]
    effects = {}
    for bit, name in ((VECTOR, "向量"), (EXPAND, "查询扩展"), (RANK, "医学重排"), (FILTER, "限定筛选")):
        diff = [counts[k | bit] - counts[k] for k in range(16) if not k & bit]
        effects[name] = (statistics.mean(diff), min(diff), max(diff))
    return effects


def check_top5(svc, rows, ids):
    other = {}
    for key in [LIGHT, FULL]:
        with variant(svc, key):
            ranks = [encode(svc.search, row["query"], ids, 5) for row in rows]
        groups = {}
        for row, rank in zip(rows, ranks, strict=True):
            group = row["dataset"] + "·" + row["group"]
            counts = groups.setdefault(group, dict(passed=0, total=0))
            counts["passed"] += int(success(row, rank))
            counts["total"] += 1
        other[key] = dict(sorted(groups.items()))
    return other


def percentiles(ms):
    values = sorted(ms)
    return [round(statistics.median(values), 4), round(values[math.ceil(.95 * len(ms)) - 1], 4)]


def timing(svc, rows, ids, expected, rounds):
    """预热后交错同题计时，核对全部结果。使用独立的实际轻量服务，未接入网络。"""
    light = rag.RAGService(public_only=True)
    try:
        funcs = {LIGHT: light.search, FULL: svc.search}
        for search in funcs.values():
            for row in rows[:20]:
                search(row["query"], 3)
        rng = random.Random(SEED)
        order = list(range(len(rows)))
        samples = {key: [] for key in funcs}
        for run in range(rounds):
            rng.shuffle(order)
            current = {key: [] for key in funcs}
            for j, i in enumerate(order):
                for key in ([LIGHT, FULL] if (j + run) % 2 else [FULL, LIGHT]):
                    query = rows[i]["query"]
                    start = time.perf_counter_ns()
                    hits = funcs[key](query, 3)
                    current[key].append((time.perf_counter_ns() - start) / 1e6)
                    if [ids[h["question"]] for h in hits] != expected[key][i]:
                        raise RuntimeError("计时返回的标题与消融结果不一致")
            for key in funcs:
                samples[key].append(current[key])
            if svc.vector_status != "混合检索":
                raise RuntimeError("计时期间向量查询回退")
        return {k: dict(overall=percentiles(list(itertools.chain.from_iterable(vals))),
                        runs=[percentiles(v) for v in vals], count=sum(map(len, vals)))
                for k, vals in samples.items()}
    finally:
        light.db.close()


TOOL_VARIANTS = {"full": "完整校验", "no_bmi": "去掉 BMI 来源核对", "no_pair": "去掉对比来源核对",
                 "no_reminder": "去掉提醒意图和原文时间核对", "internal": "仅检查参数自洽", "schema": "仅检查参数格式"}


def tool_accepts(case, mode, svc, specs):
    """只模拟准入判断。内部自洽检查仍要求身高体重范围、同项同单位、合法日期。"""
    name, msg = case["tool"], case["message"]
    try:
        args = health_agent.parse_args(json.dumps(case["args"]), specs[name])
        if mode == "schema":
            return True
        if name == "calculate_bmi" and mode in ("internal", "no_bmi"):
            return 30 <= args["height_cm"] <= 300 and .1 <= args["weight_kg"] <= 800
        if name == "compare_measurements" and mode in ("internal", "no_pair"):
            a, b = [args[k + "_code"].strip().upper() for k in ("previous", "current")]
            return a == b and canonical_unit(a, args["previous_unit"]) == canonical_unit(b, args["current_unit"])
        if name == "draft_reminder" and mode in ("internal", "no_reminder"):
            val = args["local_time"]
            fmt = "%Y-%m-%d %H:%M"
            return datetime.strptime(val, fmt).strftime(fmt) == val
        result, _ = health_agent.execute(name, args, msg, svc.search, [])
        return bool(result["references"]) if name == "search_knowledge" else True
    except (ValueError, ArithmeticError):
        return False


def tool_results(svc):
    specs = {t["function"]["name"]: t for t in health_agent.TOOLS}
    data = {}
    for group, file in [("回归", "tools"), ("挑战", "challenge_tools")]:
        items = cases(file)
        outcomes = {mode: [tool_accepts(row, mode, svc, specs) for row in items] for mode in TOOL_VARIANTS}
        for mode, accepted in outcomes.items():
            good = sum(ok and c["valid"] for ok, c in zip(accepted, items))
            bad = sum(ok and not c["valid"] for ok, c in zip(accepted, items))
            print("工具", group, TOOL_VARIANTS[mode], "正确放行", good, "误放", bad)
        data[group] = dict(items=items, outcomes=outcomes)
    return data


def fingerprints():
    names = ["compete/" + n for n in ("knowledge/public_qa.json", "rag_store.py", "rag_service.py",
             "evidence.py", "medical_terms.py", "measurements.py", "health_agent.py", "embedding.py",
             "build_vector_index.py", "app.py")]
    names.extend(f"tests/cases/{n}.json" for n in ("retrieval", "challenge", "tools", "challenge_tools", "citations"))
    return {n: hashlib.sha256((ROOT / n).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for n in names}


def write_results(path, var, data):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    contents = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    path.write_text("const " + var + " = " + contents.replace("<", "\\u003c") + ";\n",
                    encoding="utf8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="允许首次下载校验过的公开向量模型")
    parser.add_argument("--rounds", type=int, default=5, help="交错计时轮数，默认 5 轮")
    parser.add_argument("--output", type=Path, help="指定网页报告的数据文件，不指定则只输出摘要")
    opts = parser.parse_args()
    if opts.rounds < 3:
        parser.error("计时至少 3 轮")
    docs, rows = corpus()
    titles = [doc["question"] for doc in docs]
    ids = {name: i + 1 for i, name in enumerate(titles)}
    svc = make_service(opts.download)
    try:
        results = compare(svc, rows, ids)
        for group in ("回归", "挑战"):
            for n, metric in ((1, "首条"), (2, "双主题"), (0, "留空")):
                print(group, metric, "打开模块后的通过题数变化（均值、最小、最大）",
                      factorial_effects(rows, results, group, n))
        top5 = check_top5(svc, rows, ids)
        tools = tool_results(svc)
        citations = [dict(text=t, n=n, expected=expected, observed=evidence.verify_citations(t, [None]*n)[1])
                     for t, n, expected in cases("citations")]
        latency = timing(svc, rows, ids, results, opts.rounds)
        print("同题交错计时（中位数、P95，单位毫秒）", latency)
        print("旧口径复核", top5)
        if opts.output:
            write_results(opts.output, "STUDY", dict(
                cases=rows, titles=titles, hits=results, labels={k: label(k) for k in LABELS | dict.fromkeys(CONFIGS)},
                tools=tools, toolLabels=TOOL_VARIANTS, citations=citations, timing=latency, top5=top5,
                seed=SEED, threshold=svc.threshold, modelVersion=REVISION, sha256=fingerprints()))
    finally:
        svc.db.close()


if __name__ == "__main__":
    main()
