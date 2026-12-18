"""使用隔离临时会话，对真实模型与文献查询做小规模冒烟测试。只使用公开示例问题。"""

import argparse
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
from start_local import local_provider


def run(folder):
    url, key = local_provider()
    os.environ.update(
        LLM_BASE_URL=url,
        LLM_API_KEY="",
        LLM_MODEL="qwen4-max",
        ENABLE_RAG="public",
        ENABLE_OCR="0",
        HEALTH_DB=str(Path(folder) / "trial.sqlite"),
    )
    import app

    app.API_KEY = key
    c = app.app.test_client()
    home = c.get("/personal")
    c.environ_base["HTTP_X_HEALTH_VIEW"] = home.headers["X-Health-View"]

    def ask(q, sid="", web=True):
        started = time.monotonic()
        response = c.post(
            "/api/personal/chat",
            json=dict(question=q, mode="temporary", assistant=True, session_id=sid, literature=web),
        )
        if response.status_code != 200:
            raise RuntimeError(f"测试请求返回 {response.status_code}")
        r = response.json
        print(
            f"{time.monotonic()-started:.1f} 秒",
            q,
            r["mode"],
            " → ".join(r["trace"]),
            r["answer"],
            [d["source"] for d in r["references"]],
            sep="\n",
            flush=True,
        )
        return r

    failures = []

    def check(ok, label):
        if not ok:
            failures.append(label)

    first = ask("你觉得20多岁头发白一般在基因上是什么原因")
    check(
        "IRF4" in first["answer"]
        and "血糖" not in str(first["references"])
        and any(d.get("support") and "ncomms10815" in d["url"] for d in first["references"]),
        "基因研究",
    )
    second = ask("那我就一定携带这个变异吗？", first["session_id"])
    check(
        any(w in second["answer"] for w in ("不能", "无法", "不一定", "不能据此", "没法"))
        and "血糖" not in str(second["references"]),
        "个体判断",
    )
    paper = ask("请查 PubMed 论文，解释乳糖不耐受为什么会胀气。")
    check(
        any(
            r.get("support") and r["url"].startswith("https://pubmed.ncbi.nlm.nih.gov/")
            for r in paper["references"]
        ),
        "外部文献",
    )
    basic = ask("人为什么会起鸡皮疙瘩？只讲生理原理。", web=False)
    check(
        basic.get("background_claims")
        and not basic["references"]
        and not any("PubMed" in step for step in basic["trace"]),
        "无外查通用解释",
    )
    pressure = ask("自己拿袖带量，上面那个数一会高一会低，怎么量才准？")
    check(any("cdc.gov" in r["url"] for r in pressure["references"]) and "袖带" in pressure["answer"], "袖带")
    anemia = ask("贫血会不会让糖化血红蛋白的结果失真？")
    check("缺铁" in anemia["answer"] and any("niddk" in r["url"] for r in anemia["references"]), "贫血")
    if failures:
        raise SystemExit("未通过：" + "、".join(failures))
    print("六组检查通过。断言仅覆盖预期行为，仍需阅读答案核对。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="真实百炼调用会产生费用，补查会向 Europe PMC 发送医学主题词。"
    )
    parser.add_argument("--aliyun", action="store_true", required=True)
    parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        run(folder)
