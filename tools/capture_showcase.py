"""在随机本地端口、独立临时档案上实拍。仅修改示例进程和浏览器的随访时钟，不读取日常档案。"""

from pathlib import Path
import io
import json
import logging
import os
import secrets
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "build" / "showcase4"
WORK.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "compete"))
from start_local import local_provider


def run():
    url, key = local_provider()
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            LLM_BASE_URL=url,
            LLM_API_KEY="",
            ENABLE_RAG="public",
            ENABLE_OCR="1",
            OCR_ENGINE="rapidocr",
            LLM_MODEL="qwen4-max",
            HEALTH_DB=tmp + "/film.sqlite3",
        )
        import app, routine

        assert Path(app.app.config["HEALTH_DB"]).parent.resolve() == Path(tmp).resolve()
        app.API_KEY = key
        app.app.config["DESKTOP_REMINDERS"] = True
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge", headless=True)
                film(browser, f"http://127.0.0.1:{server.server_port}", routine)
                browser.close()
        finally:
            server.shutdown()


def film(browser, root, routine):
    p = browser.new_page(viewport=dict(width=1136, height=830), device_scale_factor=2, locale="zh-CN")
    p.set_default_timeout(14000)
    p.on("dialog", lambda d: d.accept())
    p.on("pageerror", lambda e: print("脚本异常", str(e)[:120]))
    meta = {}
    results = {}

    def save():
        (WORK / "frames.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf8")
        (WORK / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8"
        )

    def snap(name, targets="", style="", page=None):
        page = page or p
        page.wait_for_timeout(100)
        rects = {}
        for item in targets.split("|"):
            if not item:
                continue
            obj = page.locator(item).last
            if obj.count() and obj.is_visible():
                rects[item] = [round(x) for x in obj.bounding_box().values()]
        page.screenshot(path=str(WORK / (name + ".png")), animations="disabled", style=style)
        meta[name] = dict(size=list(page.viewport_size.values()), rects=rects)
        save()

    def align(selector, offset=12):
        p.locator(selector).last.evaluate(
            """(e,off)=>{const s=document.getElementById('scroll');s.scrollTop+=e.getBoundingClientRect().top-s.getBoundingClientRect().top-off}""",
            offset,
        )

    def ask(name, q, typed=True):
        p.wait_for_selector("#send:enabled")
        if typed:
            p.fill("#question", "")
            for index in range(1, 6):
                p.fill("#question", q[: max(1, round(len(q) * index / 5))])
                snap(name + "-type" + str(index), "#question|#send")
        n = p.locator(".answer").count()
        with p.expect_response(lambda r: r.url.endswith("/api/personal/chat"), timeout=71000) as event:
            p.click("#send")
            k = 0
            seen = set()
            for _ in range(155):
                p.wait_for_timeout(310)
                if p.locator(".answer").count() > n:
                    break
                if p.locator(".pending").count():
                    t = p.locator(".pending").last.text_content()
                    if t not in seen:
                        seen.add(t)
                        k += 1
                        snap(name + "-wait" + str(k), ".user|.pending")
        data = event.value.json()
        assert data.get("success"), data.get("error")
        p.wait_for_selector("#send:enabled")
        keys = ["mode", "answer", "facts", "trace", "references", "proposal"]
        results[name] = {k: data[k] for k in keys if k in data}
        print(name, data["mode"], data["trace"], data.get("proposal", {}).get("text", ""), flush=True)
        align(".user")
        snap(name, ".user|.mode|.steps>summary|.answer|.offer|.saved|.weekly|.sources>summary|#today")
        return data

    p.goto(root)
    p.wait_for_selector("#send:enabled")
    assert p.inner_text("#modelName") == "Qwen4 Max"
    snap("home", "#space|#scope|#send|#ideas|#question|#welcome")
    p.click("#space")
    p.wait_for_selector("#account:enabled")
    snap("new", "#side|#account|#login [value=create]")
    p.fill("#account", "虚构档案")
    p.fill("#password", secrets.token_hex(14))
    p.click("[value=create]")
    p.wait_for_selector("#consultMode:enabled")
    p.select_option("#consultMode", "private")
    # 服务地址为本机私有配置，拍摄时仅遮去包含域名的文字行。
    snap(
        "options",
        "#side|#saveMode|#autoSettings|#consultMode|#desktopBox",
        " #explain {visibility:hidden}",
    )
    p.click("#saveMode")
    p.wait_for_selector("#side", state="hidden")
    p.wait_for_selector("#toast", state="hidden")
    snap("profile", 'a[href="/records"]|#scope')
    with p.expect_popup() as info:
        p.click('a[href="/records"]')
    rec = info.value
    rec.wait_for_selector("#desk")
    snap("records", "#desk|label.upload|#report", page=rec)
    now = datetime.now()
    vals = [7.5, 7, 7.5, 6.5, 7, 6.5, 7, 6.5, 6, 5.5, 6, 5.5, 6.5, 6]
    rows = [f"{(now-timedelta(days=13-i)):%Y-%m-%d},睡眠时长,{v},小时" for i, v in enumerate(vals)]
    rows.append(f"{(now-timedelta(days=15)):%Y-%m-%d},ALT,28,U/L")
    csv = "日期,指标,数值,单位\n" + "\n".join(rows)
    rec.set_input_files(
        "#wearable", dict(name="模拟设备记录.csv", mimeType="text/csv", buffer=csv.encode())
    )
    rec.wait_for_selector("#pending .edit >> nth=14")
    rec.locator("#review").evaluate('e=>e.scrollIntoView({block:"start",behavior:"instant"})')
    snap("rows", "#review|#pending .edit:first-child", page=rec)
    rec.check("#confirm")
    rec.locator("#save").evaluate('e=>e.scrollIntoView({block:"center",behavior:"instant"})')
    snap("verified", "#confirm|#save", page=rec)
    rec.click("#save")
    rec.wait_for_selector("#review", state="hidden")
    rec.get_by_text("15 条", exact=True).first.wait_for()
    rec.locator("#count").evaluate('e=>e.scrollIntoView({block:"start",behavior:"instant"})')
    snap("table", "#count|#table", page=rec)
    rec.close()
    p.click("#toggle")
    p.set_viewport_size(dict(width=900, height=842))
    ask("memo", "最近是考试周，我每天晚上九点喝咖啡，经常复习到凌晨。")
    p.click("#toggle")
    snap("reset", "#fresh|.saved")
    p.click("#fresh")
    p.click("#toggle")
    r = ask("sleep", "我最近上课总犯困。结合我的记录看看原因，帮我定个睡眠计划。")
    assert r.get("proposal") and r["references"]
    p.locator(".steps>summary").last.click()
    align(".user")
    snap("tools", ".user|.steps|.answer|.steps>summary")
    p.locator(".steps>summary").last.click()
    align(".mode")
    snap("reply", ".mode|.answer|.steps>summary")
    fact = "#messages > details:not(.sources):not(.steps)"
    p.locator(fact + ">summary").last.click()
    align(fact)
    snap("facts", fact + "|.fact|.sources>summary")
    p.locator(fact + ">summary").last.click()
    p.locator(".sources>summary").last.click()
    p.locator(".sources details summary").first.click()
    align(".sources")
    snap("rag", ".sources|.sources a|.weekly")
    p.locator(".sources>summary").last.click()
    if p.locator(".weekly").count():
        align(".weekly")
        snap("chart", ".weekly|.offer|.plot|.actions button:first-child")
    align(".offer")
    snap("plan", ".offer|.actions button:first-child")
    p.locator(".actions button").first.click()
    p.wait_for_selector("#today")
    p.wait_for_selector("#send:enabled")
    snap("accepted", "#today|.user|.answer|.saved")
    ask("check", "今天打卡")
    p.click("#dashboard")
    p.wait_for_selector("#board .strip")
    snap("board", "#board|.strip|#plans article|#chart")
    p.click("#leaveBoard")
    days = r["proposal"]["days"]
    results["delay"] = days
    # 只向前推进临时档案的随访时钟，网页会从真实到期接口取得回访问句。
    with patch.object(routine, "now", return_value=routine.now() + timedelta(days=days, minutes=1)):
        p.clock.set_fixed_time(routine.now().astimezone())
        p.reload()
        p.wait_for_selector(".checkin")
        if p.locator("#fresh").is_visible() and p.locator("#fresh").bounding_box()["x"] >= 0:
            p.click("#toggle")
        snap("due", ".checkin|#today|.checkin button:first-of-type")
        p.locator(".checkin button").first.click()
        f = ask("feedback", "睡眠计划没坚持，晚自习结束太晚，回去就忘了记录。")
        if f.get("proposal"):
            align(".offer")
            snap("replan", ".offer|.actions button:first-child")
            p.locator(".actions button").first.click()
            p.wait_for_selector('.answer:has-text("已更新计划")')
            snap("changed", ".answer|.user|#today|.offer")
        p.click("#attach")
        snap("attach", "#files|#readReport")
        p.click("#readReport")
        img = Image.new("RGB", (830, 160), "white")
        ImageDraw.Draw(img).text(
            (55, 29),
            "ALT    35 U/L",
            fill="#192e2a",
            font=ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 70),
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        img.save(WORK / "sample.png")
        p.set_input_files(
            "#reportImage", dict(name="模拟检验单.png", mimeType="image/png", buffer=buf.getvalue())
        )
        p.get_by_text("识别到 1 项", exact=False).wait_for(timeout=25000)
        assert "35" in p.input_value("#reportRows")
        snap("ocr", "#reportScan|#askReport|#reportRows")
        p.click("#askReport")
        snap("filled", "#question|#send")
        ask("report", "", False)
        ask("medical", "我对青霉素过敏，正在服用华法林，以前得过胃炎。")
        align(".offer")
        snap("conditions", ".offer|.actions button:first-child")
        p.locator(".actions button").first.click()
        p.wait_for_selector('.answer:has-text("已新增 3 条")')
        snap("confirmed", ".answer|.saved")
        m = ask("drug", "这两天头疼，能吃布洛芬吗？")
        assert m["references"] and "出血" in m["answer"]
        p.locator(".sources>summary").last.click()
        p.locator(".sources details summary").last.click()
        align(".sources")
        snap("label", ".sources|.sources a")
        ask("brief", "帮我整理就诊小结，重点是上课犯困和最近的睡眠情况。")
        align(".answer")
        snap("visit", ".answer")
        p.locator("#scroll").evaluate("e=>e.scrollTop=e.scrollHeight")
        snap("end", ".answer")
    save()


if __name__ == "__main__":
    run()
