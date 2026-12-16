"""对固定的公开样本进行本地回放评测，不读取个人语料或调用语言模型。"""
import argparse
import json
import math
import os
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "compete"))
os.environ["ENABLE_RAG"] = "public"
from evidence import verify_citations
from health_agent import TOOLS, execute, parse_args
from rag_store import PUBLIC, load_docs
from rag_service import RAGService


def cases(name):
    return json.loads((BASE / "cases" / (name + ".json")).read_text(encoding="utf8"))


def tool_checks(service):
    specs = {t["function"]["name"]: t for t in TOOLS}
    failures = []
    rows = cases("tools")
    for i, item in enumerate(rows):
        try:
            name = item["tool"]
            args = parse_args(json.dumps(item["args"]), specs[name])
            value, _ = execute(name, args, item["message"], service.search, [])
            ok = bool(value["references"]) if name == "search_knowledge" else True
        except (ValueError, ArithmeticError):
            ok = False
        if ok != item["valid"]:
            failures.append(i + 1)
    return len(rows), failures


def citation_checks():
    rows = cases("citations")
    failures = [i + 1 for i, (text, count, status) in enumerate(rows)
                if verify_citations(text, [None] * count)[1] != status]
    return len(rows), failures


def retrieval(service, show_misses=False):
    results = defaultdict(list)
    for case in cases("retrieval"):
        start = time.perf_counter()
        hits = service.search(case["query"], 5)
        elapsed = (time.perf_counter() - start) * 1000
        titles = [hit["question"] for hit in hits]
        targets = set(case["targets"])
        ranks = [i + 1 for i, name in enumerate(titles) if name in targets]
        if show_misses:
            passed = not hits if not targets else targets.issubset(titles[:3]) if len(targets) > 1 else 1 in ranks
            if not passed:
                print("未命中", case["group"], case["query"], "目标", sorted(targets), "返回", titles[:3])
        dcg = sum(1 / math.log2(1 + r) for r in ranks)
        ideal = sum(1 / math.log2(2 + i) for i in range(min(5, len(targets))))
        results[case["group"]].append({
            "n": len(targets), "hit": int(1 in ranks), "top3": int(targets.issubset(titles[:3])),
            "recall": len(ranks) / max(len(targets), 1), "empty": int(not hits),
            "mrr": 1 / min(ranks) if ranks else 0, "ndcg": dcg / ideal if ideal else 0,
            "ms": elapsed
        })
    return results


def describe(name, rows):
    total = len(rows)
    ms = sorted(r["ms"] for r in rows)
    stats = {"样本": total, "P95毫秒": round(ms[math.ceil(total * .95)-1], 2)}
    if rows[0]["n"]:
        stats.update({"首条命中": sum(r["hit"] for r in rows), "前三全部覆盖": sum(r["top3"] for r in rows)})
        for key in ("recall", "mrr", "ndcg"):
            stats[key.upper() + "@5"] = round(statistics.mean(r[key] for r in rows), 4)
    else:
        stats["正确留空"] = sum(r["empty"] for r in rows)
    print(name, json.dumps(stats, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--onnx", action="store_true", help="增加真实量化向量和混合检索对照")
    parser.add_argument("--download", action="store_true", help="首次使用时允许下载并校验固定版本模型")
    parser.add_argument("--show-misses", action="store_true", help="列出首条、前三覆盖或留空未达到预期的检索项")
    args = parser.parse_args()
    svc = RAGService(public_only=True)
    try:
        print("关键词和规则排序")
        for group, rows in retrieval(svc, args.show_misses).items():
            describe(group, rows)
        if args.onnx:
            from build_vector_index import build_index
            from embedding import OnnxEncoder
            svc.model = OnnxEncoder(download=args.download)
            svc.index = build_index(list(load_docs(PUBLIC)), svc.model)
            print("BM25 + FAISS + 融合与规则排序")
            for group, rows in retrieval(svc, args.show_misses).items():
                describe(group, rows)
        failed = False
        for name, (count, errors) in (("工具参数回放", tool_checks(svc)), ("引用编号检查", citation_checks())):
            print(f"{name} {count-len(errors)}/{count}，失败编号 {errors}")
            failed |= bool(errors)
        return int(failed)
    finally:
        svc.db.close()


if __name__ == "__main__":
    raise SystemExit(main())
