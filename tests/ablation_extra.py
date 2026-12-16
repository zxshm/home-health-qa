"""探索性检查。跟踪每个检索阶段的候选，逐条移除资料，再测试保留首条和补位。"""
import argparse
import json
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from ablation import (FULL, LIGHT, ROOT, build_index, corpus, encode, evidence, fingerprints, make_service,
                      rag, success, variant, write_results)


def read_study(filename="results", variable="STUDY"):
    raw = (ROOT / "docs" / "ablation" / (filename + ".js")).read_text("utf8")
    prefix = "const " + variable + " = "
    if not raw.startswith(prefix) or not raw.endswith(";\n"):
        raise ValueError("实验文件格式不正确")
    return json.loads(raw[len(prefix):-2])


def inspect_stages(svc, rows, ids):
    """保持每路召回上限不变，保留截断前三名之前的完整排名。"""
    stages = []
    rerank = rag.rerank

    def trace(query, fused, top_k):
        def numbers(batch):
            return [ids[hit["question"]] for hit in batch]

        eligible = [hit for hit in fused if evidence.supported(query, hit)]
        ordered = rerank(query, fused, len(fused))
        stages.append(dict(fused=numbers(fused), eligible=numbers(eligible), ordered=numbers(ordered)))
        return ordered[:top_k]

    with variant(svc, FULL), patch.object(rag, "rerank", trace):
        for row in rows:
            svc.search(row["query"], 3)
    return stages


def split_query(query, whole, retrieve):
    """整句无候选时保持留空。有逗号时保留整句首位，每个分句优先保留一条。"""
    left, sep, right = query.replace(",", "，").partition("，")
    if not whole or not sep or not left.strip() or not right.strip():
        return whole
    first = retrieve(left.strip())[:1]
    second = retrieve(right.strip())[:1]
    return list(dict.fromkeys(whole[:1] + first + second + whole[1:]))[:3]


def split_trials(svc, rows, ids, whole):
    additional = 0

    def retrieve(text):
        nonlocal additional
        additional += 1
        return encode(svc.search, text, ids)

    with variant(svc, FULL):
        split = [split_query(row["query"], found, retrieve)
                 for row, found in zip(rows, whole, strict=True)]
    return split, additional


def recombine(rows):
    """从原双主题题目拆出左右分句，排除原组合与两个目标相同的组合。"""
    first, second = [], []
    for i, row in enumerate(rows):
        if row["dataset"] != "挑战" or row["group"] != "双主题":
            continue
        left, right = row["query"].split("，")
        first.append((i, left, row["targets"][0]))
        second.append((i, right, row["targets"][1]))
    return [dict(left=i, right=j, query=left + "，" + right, targets=[a, b])
            for i, left, a in first for j, right, b in second if i != j and a != b]


def recombined_trials(svc, rows, ids):
    paired = recombine(rows)
    outcomes = {}
    for config in (LIGHT, "B3", "B11", FULL):
        with variant(svc, config):
            outcomes[config] = [encode(svc.search, row["query"], ids) for row in paired]
    outcomes["split"], extra = split_trials(svc, paired, ids, outcomes[FULL])
    passes = {k: [success(row, ranks) for row, ranks in zip(paired, batch, strict=True)]
              for k, batch in outcomes.items()}
    changes = Counter(zip(passes[FULL], passes["split"], strict=True))
    print("重组题", len(paired), "完整命中", {key: sum(vals) for key, vals in passes.items()},
          "分句相对完整混合新增通过", changes[False, True], "新增失败", changes[True, False])
    return dict(pairs=[[r["left"], r["right"]] for r in paired], hits=outcomes, extraCalls=extra)


def without_target(docs, cases):
    service = make_service()
    ids = {doc["question"]: i + 1 for i, doc in enumerate(docs)}
    results = {key: [None] * len(cases) for key in (LIGHT, FULL)}
    try:
        for target in range(1, len(docs)+1):
            subset = [doc for j, doc in enumerate(docs, 1) if j != target]
            with patch.object(rag, "load_docs", lambda path: iter(subset)):
                reduced = rag.RAGService(public_only=True)
            try:
                reduced.model = service.model
                reduced.index = build_index(subset, service.model)
                reduced.vector_status = "混合检索"
                reduced.threshold = service.threshold
                if reduced.count != len(docs)-1 or reduced.index.ntotal != reduced.count:
                    raise RuntimeError("删去目标后的库不匹配")
                for key in results:
                    with variant(reduced, key):
                        for i, case in enumerate(cases):
                            if case["targets"] != [target]:
                                continue
                            found = encode(reduced.search, case["query"], ids)
                            if target in found:
                                raise RuntimeError("被移除的目标仍出现在检索结果中")
                            results[key][i] = found
            finally:
                reduced.db.close()
    finally:
        service.db.close()
    return results


def fill_tail(full, filtered):
    """固定医学重排第一名，其余位置从通过限定筛选的融合队列补齐。"""
    return list(dict.fromkeys(full[:1] + filtered))[:3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="指定报告的探索性数据文件")
    opts = parser.parse_args()
    docs, rows = corpus()
    study = read_study()
    if rows != study["cases"] or study["sha256"] != fingerprints():
        raise ValueError("当前代码或题组与主实验不同，请先重跑主实验")
    hits = study["hits"]
    ids = {doc["question"]: i + 1 for i, doc in enumerate(docs)}
    svc = make_service()
    try:
        stages = inspect_stages(svc, rows, ids)
        split, calls = split_trials(svc, rows, ids, hits[FULL])
        print("原题组分句额外检索次数", calls)
        combined = recombined_trials(svc, rows, ids)
    finally:
        svc.db.close()
    for key, stage in (("B3", "fused"), ("B11", "eligible"), (FULL, "ordered")):
        if [trace[stage][:3] for trace in stages] != hits[key]:
            raise RuntimeError("过程记录与主实验前三名不一致")
    missing = without_target(docs, rows)
    filled = [fill_tail(a, b) for a, b in zip(hits[FULL], hits["B11"], strict=True)]
    for group in ("回归", "挑战"):
        subset = [i for i, c in enumerate(rows) if c["dataset"] == group]
        for n in (1, 2):
            selected = [i for i in subset if len(rows[i]["targets"]) == n]
            def covered(stage):
                return sum(set(rows[i]["targets"]) <= set(stages[i][stage]) for i in selected)
            print(group, n, "个目标，融合、限定、重排后仍完整保留的题数",
                  [covered(stage) for stage in ("fused", "eligible", "ordered")], "/", len(selected))
        for key in missing:
            one = [i for i in subset if len(rows[i]["targets"]) == 1]
            matched = [i for i in one if rows[i]["targets"][0] in hits[key][i]]
            print(group, key, "删去目标后留空", sum(missing[key][i] == [] for i in one), "/", len(one),
                  "原先前三命中的题转为留空", sum(missing[key][i] == [] for i in matched), "/", len(matched))
        for name, batch in (("融合补位", filled), ("分句补位", split)):
            print(group, name, "按目标数统计通过题数", dict(Counter(
                len(rows[i]["targets"]) for i in subset if success(rows[i], batch[i]))))
    if opts.output:
        write_results(opts.output, "EXTRA", dict(
            missing=missing, filled=filled, stages=stages, abstracts=[d["answer"][:400] for d in docs],
            split=split, extraCalls=calls, recombined=combined,
            sha256=fingerprints()))


if __name__ == "__main__":
    main()
