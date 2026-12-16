"""只对固定公开短文和合成题做复核评测。默认离线，不保存模型输出或凭据。"""
import argparse
import json
import os
import random
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "compete"))
from answer_review import review_answer
from evidence import as_reference
from rag_store import PUBLIC, load_docs


def cases(name):
    return json.loads((BASE / "cases" / (name + ".json")).read_text("utf8"))


def claims():
    docs = list(load_docs(PUBLIC))
    rng = random.Random(20261217)
    tasks = []
    for n, query, good, bad, unknown in cases("review")["facts"]:
        source = as_reference(docs[n - 1])
        for label, text in (("支持", good), ("反驳", bad), ("不足", unknown)):
            tasks.append((n, label, query, text, source))
        items = [good, bad, unknown]
        rng.shuffle(items)
        tasks.append((n, "混合", query, "".join(items), source))
    rng.shuffle(tasks)
    return tasks


def questions():
    tasks = []
    for item in cases("challenge"):
        if item.get("truth"):
            tasks.append(("纠错" if item["truth"] == "错" else "正例", item["query"], item["targets"]))
        if item["group"] == "超范围":
            tasks.append(("超范围", item["query"], []))
    titles = [d["question"] for d in load_docs(PUBLIC)]
    for q, *ids in cases("review")["combined"]:
        tasks.append(("双主题" if ids else "限定", q, [titles[n-1] for n in ids]))
    for n, _, _, _, unknown in cases("review")["facts"]:
        tasks.append(("无依据陈述", unknown, []))
    for group, query, *ids in cases("transfer"):
        tasks.append(("追加·" + group, query, [titles[n-1] if n else None for n in ids]))
    return tasks


def negative_queries(topics):
    return {item["query"] for item in cases("challenge")
            if item["group"] == "超范围" and item["topic"] in topics}


def trials(app, jobs, live_qa, fixed=True):
    def check(task):
        n, label, question, draft, source = task
        text, status, meta = review_answer(question, draft, [source], app.review_completion)
        visible = source["answer"] in text
        if status == "review_failed":
            outcome = "异常"
        elif visible:
            outcome = "展示原文"
        else:
            outcome = "留空"
        kinds = tuple(meta.get(k, 0) for k in ("supported", "contradicted", "unknown"))
        return n, label, outcome, kinds

    def answer(task):
        group, q, expected = task
        with app.app.test_client() as client:
            reply = client.post("/api/qa", json={"question": q})
            result = reply.get_json() or {}
        state = result.get("evidence", "请求异常")
        used = {r["question"] for r in result.get("references", [])
                if r["answer"] in result.get("response", "")}
        meta = result.get("review", {})
        if not expected:
            ok = state == "insufficient" and not used
        elif len(expected) == 2:
            refs = result.get("references", [])
            ordered = [refs[i-1]["question"] if i else None for i in meta.get("parts", [])]
            ok = ordered == expected and used == set(expected) - {None}
        else:
            ok = used == set(expected)
            if group in ("纠错", "正例", "追加·需纠正"):
                ok = ok and meta.get("relation") == ("S" if group == "正例" else "C")
        return group, state, ok

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        if fixed:
            results = list(pool.map(check, claims()))
            print("按预期、显示状态和核验标签（支持、反驳、不足）统计", flush=True)
            print(dict(Counter((label, outcome, kinds) for _, label, outcome, kinds in results)), flush=True)
            print("需核对的编号", [(n, label, state, kinds) for n, label, state, kinds in results
                              if ("展示原文" if label in ("支持", "混合") else "留空") != state
                              or (label == "混合" and kinds != (1, 1, 1))], flush=True)
        if live_qa:
            rows = questions()
            responses = list(pool.map(answer, rows))
            for subset in (range(1, 13), range(13, 27)):
                included = negative_queries(subset)
                extra = [out for out, task in zip(responses, rows, strict=True)
                         if task[0] == "超范围" and task[1] in included]
                print("超范围题组", subset.start, subset.stop-1, dict(Counter(extra)), flush=True)
            print("问答组、状态、是否满足来源与陈述关系或按预期留空", dict(Counter(responses)), flush=True)
            print("未通过序号", [i for i, (_, _, ok) in enumerate(responses, 1) if not ok], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="发送固定的合成草稿和公开资料，可能计费")
    parser.add_argument("--qa", action="store_true", help="另通过问答接口做生成与核验，可能计费")
    parser.add_argument("--only-qa", action="store_true", help="只评测问答，跳过独立草稿复核")
    args = parser.parse_args()
    if args.only_qa:
        args.qa = True
    print("固定草稿", 0 if args.only_qa else len(claims()), "问答", len(questions()) if args.qa else 0)
    if args.run:
        os.environ.update(ENABLE_RAG="public", ENABLE_OCR="0", EVIDENCE_REVIEW="auto")
        import app
        if not app.MODEL_ID or not app.BASE_URL.startswith(("https://", "http://localhost:", "http://127.0.0.1:")):
            parser.error("请先配置安全的模型服务地址和模型名")
        trials(app, 2, args.qa, not args.only_qa)


if __name__ == "__main__":
    main()
