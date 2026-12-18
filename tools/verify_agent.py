"""在独立临时档案中调用真实 Qwen4 Max，验证任务、会话计算和双路检索。"""

import argparse
from datetime import date, timedelta
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time


def run(folder):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "compete"))
    from start_local import local_provider

    url, key = local_provider()
    os.environ.update(
        LLM_BASE_URL=url,
        LLM_API_KEY="",
        LLM_MODEL="qwen4-max",
        ENABLE_RAG="public",
        ENABLE_OCR="0",
        HEALTH_DB=str(Path(folder) / "test.sqlite"),
    )
    import app

    app.API_KEY = key
    app.app.config.update(DESKTOP_REMINDERS=False, HEALTH_DB=os.environ["HEALTH_DB"])
    client = app.app.test_client()
    response = client.post(
        "/api/profile", json=dict(action="create", name=secrets.token_hex(9), password=secrets.token_hex(16))
    )
    client.environ_base["HTTP_X_HEALTH_VIEW"] = response.headers["X-Health-View"]

    def post(path, **data):
        response = client.post("/api/" + path, json=data)
        if response.status_code != 200:
            raise RuntimeError(f"{path} 返回 {response.status_code}")
        return response.json

    post("personal/settings", confirmed=True, mode="private", learn=True, follow=True)
    post(
        "records",
        confirmed=True,
        records=[
            dict(
                code="SLEEP",
                value=str(6 if i < 7 else 7),
                unit="小时",
                date=str(date.today() - timedelta(days=i)),
            )
            for i in range(14)
        ],
    )
    post(
        "personal/library",
        confirmed=True,
        title="模拟作息",
        pages=["睡眠记录：夜班为晚上十点到次日六点，回家后八点入睡，卧室临街很吵。"],
    )
    sid = ""

    def ask(q):
        nonlocal sid
        start = time.monotonic()
        result = post("personal/chat", question=q, mode="private", assistant=True, session_id=sid)
        sid = result["session_id"]
        print(
            f"{time.monotonic()-start:.1f} 秒  {result['mode']}  " + " → ".join(result["trace"]), flush=True
        )
        return result

    def jobs():
        return client.get("/api/personal/jobs").json["jobs"]

    def check(condition, message):
        if not condition:
            raise RuntimeError(message)

    def change(q, action):
        r = ask(q)
        p = r.get("proposal", {})
        check(p.get("kind") == "reminder" and p.get("action", "create") == action, "任务草案类型不符")
        check(ask("确认保存").get("refresh"), "确认未生效")

    def tasks():
        change("每天上午十点提醒我测血糖", "create")
        j = jobs()
        check(
            len(j) == 1
            and j[0]["days"] == list(range(1, 8))
            and j[0]["at"].endswith("10:00")
            and "血糖" in j[0]["task"]
            and j[0]["job_type"] == "notify",
            "每日提醒不符",
        )
        change("换到每周一三五的晚上八点半", "edit")
        check(jobs()[0]["days"] == [1, 3, 5] and jobs()[0]["at"].endswith("20:30"), "改期不符")
        change("先把这个任务停一停", "pause")
        check(jobs()[0]["status"] == "paused", "暂停未生效")
        change("把它恢复吧", "resume")
        check(jobs()[0]["status"] == "active", "恢复未生效")
        change("把这个定时任务删掉", "delete")
        check(not jobs(), "删除未生效")

    def values():
        check("180" in ask("我身高180厘米，体重72公斤")["answer"], "未核对身高")
        check("180" in ask("我刚刚说我多高")["answer"], "追问未命中")
        check(ask("那BMI呢")["answer"].count("22.2") == 1, "BMI 计算或去重错误")
        check("23.1" in ask("体重说错了，是75公斤，重新算一下BMI")["answer"], "更正未生效")

    def sources():
        r = ask("请查我上传的作息笔记和最近两周睡眠趋势，结合科普库，帮我做个睡眠计划")
        check("临街" in str(r["facts"]) and r["charts"] and r["references"], "缺少个人片段、趋势或科普")
        check(r.get("proposal", {}).get("kind") == "plan", "没有生成行动草案")
        ask("按这个来")
        plans = [n for n in client.get("/api/personal/memory").json["items"] if n["kind"] == "plan"]
        check(len(plans) == 1 and plans[0]["due"], "未生成计划与回访")
        r = ask("请生成我的健康周报")
        check(r["mode"] == "健康周报" and "少 1 小时" in r["answer"], "周报差值错误")

    failures = []
    for label, test in [("任务生命周期", tasks), ("测量与追问", values), ("双路检索与计划", sources)]:
        sid = ""
        try:
            test()
            print(label, "通过", flush=True)
        except Exception as error:
            print(
                label, "失败", str(error) if type(error) is RuntimeError else type(error).__name__, flush=True
            )
            failures.append(label)
    if failures:
        raise SystemExit("未通过：" + "、".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="仅发送虚构数据，真实模型会计费。")
    parser.add_argument("--aliyun", required=True, action="store_true", help="使用本机已登记的百炼模型")
    parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        run(folder)
