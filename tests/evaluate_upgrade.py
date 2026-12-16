"""把新版检索和工具入口直接与冻结的基准排名逐题对照。不使用问答服务或个人资料。"""
import argparse
from collections import Counter

from ablation import (FULL, LIGHT, cases, corpus, encode, health_agent,
                      make_service, rag, success, tool_accepts)
from ablation_extra import read_study, recombine


def compare(rows, old, new, group):
    for n, label in ((1, "首条"), (1, "前三"), (2, "双主题"), (0, "留空")):
        idx = [i for i, row in enumerate(rows) if len(row["targets"]) == n and row["dataset"] == group]
        def passed(i, batch):
            if label == "前三":
                return rows[i]["targets"][0] in batch[i]
            return success(rows[i], batch[i])
        pairs = Counter((passed(i, old), passed(i, new)) for i in idx)
        print(group, label, "总数", len(idx), "旧版", pairs[True, True] + pairs[True, False],
              "新版", pairs[True, True] + pairs[False, True],
              "新增通过", pairs[False, True], "新增失败", pairs[True, False])


def run(hybrid):
    docs, rows = corpus()
    ids = {doc["question"]: i for i, doc in enumerate(docs, 1)}
    baseline = read_study()
    if list(ids) != baseline["titles"] or rows != baseline["cases"]:
        raise ValueError("题目或目标已更改，无法进行同题对照")
    key = FULL if hybrid else LIGHT
    svc = make_service() if hybrid else rag.RAGService(public_only=True)
    try:
        print("混合检索" if hybrid else "默认轻量检索")
        current = [encode(svc.search, row["query"], ids) for row in rows]
        for group in ("回归", "挑战"):
            compare(rows, baseline["hits"][key], current, group)
        group = cases("review")["combined"]
        print("新增组合题", sum(success({"targets": targets}, encode(svc.search, q, ids))
                              for q, *targets in group), "/", len(group))
        pairs = recombine(rows)
        print("分句重组完整命中", sum(success(r, encode(svc.search, r["query"], ids)) for r in pairs),
              "/", len(pairs))
        specs = {tool["function"]["name"]: tool for tool in health_agent.TOOLS}
        for dataset, name in (("回归", "tools"), ("挑战", "challenge_tools")):
            data = cases(name)
            previous = baseline["tools"][dataset]
            if previous["items"] != data:
                raise ValueError("工具测试用例不一致")
            original = sum(ok == row["valid"] for ok, row in zip(previous["outcomes"]["full"], data, strict=True))
            accepted = [tool_accepts(row, "full", svc, specs) for row in data]
            count = Counter((r["valid"], ok) for r, ok in zip(data, accepted, strict=True))
            print(dataset, "工具总数", len(data), "旧版正确", original,
                  "新版正确", count[True, True] + count[False, False],
                  "误放", count[False, True], "误拒", count[True, False])
        if hybrid and svc.vector_status != "混合检索":
            raise RuntimeError("向量查询回退，本轮数据不可用")
    finally:
        svc.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--onnx", action="store_true", help="使用已缓存向量模型增加混合对照")
    args = parser.parse_args()
    run(False)
    if args.onnx:
        run(True)
