"""录制新版对话。沿用原有隔离服务，只保存虚构问题、界面取景和公开来源。"""

import json
import secrets
import sys
import time
from datetime import date, timedelta

import capture_showcase as capture

WORK = capture.ROOT / "build" / "dialog"
WORK.mkdir(parents=True, exist_ok=True)
CASES = {
    "report": "",
    "paper": "如果有缺铁性贫血，糖化血红蛋白的结果会受影响吗？请查 PubMed 论文解释。",
    "plan": "请查我上传的作息笔记和最近两周睡眠趋势，结合科普库，帮我做个睡眠计划。",
    "milk": "请查 PubMed 论文，解释乳糖不耐受为什么会胀气。",
}


def film(browser, root, routine):
    p = browser.new_page(viewport={"width": 1256, "height": 835}, device_scale_factor=2, locale="zh-CN")
    p.set_default_timeout(9000)
    p.on("dialog", lambda dialog: dialog.accept())
    p.goto(root + "/personal")
    p.wait_for_selector("#send:enabled")
    assert p.inner_text("#modelName") == "Qwen4 Max"
    p.click("#space")
    p.fill("#account", "体验档案")
    p.fill("#password", secrets.token_hex(18))
    p.click("[value=create]")
    p.wait_for_selector("#consultMode:enabled")
    p.select_option("#consultMode", "private")
    p.check("#archive")
    p.check("#follow")
    p.uncheck("#learn")
    p.click("#saveMode")
    p.wait_for_selector("#side", state="hidden")
    p.wait_for_selector("#send:enabled")

    # 临时档案里仅放上一份检测值、睡眠记录和示例作息。
    def seed(path, **data):
        res = p.request.post(
            root + "/api/" + path,
            data=data,
            headers={"X-Health-View": p.locator('meta[name="health-view"]').get_attribute("content")},
        )
        assert res.ok, res.status

    vals = [7.5, 7, 7.5, 6.5, 7, 6.5, 7, 6.5, 6, 5.5, 6, 5.5, 6.5, 6]
    records = [
        dict(code="SLEEP", value=str(v), unit="小时", date=str(date.today() - timedelta(days=13 - i)))
        for i, v in enumerate(vals)
    ]
    seed(
        "records",
        confirmed=True,
        records=records + [dict(code="HBA1C", date="2025-07-10", value="5.8", unit="%")],
    )
    seed(
        "personal/library",
        confirmed=True,
        title="夜班作息笔记",
        pages=["睡眠记录：夜班为晚上十点到次日六点，回家后八点入睡，卧室临街很吵。"],
    )
    p.reload()
    p.wait_for_selector("#send:enabled")
    p.wait_for_selector("#toast", state="hidden")

    def snap(name, **targets):
        p.wait_for_timeout(155)
        boxes = {}
        for key, selector in targets.items():
            el = p.locator(selector).last
            if el.count() and el.is_visible():
                boxes[key] = [round(x) for x in el.bounding_box().values()]
        p.screenshot(path=WORK / (name + ".png"), animations="disabled")
        (WORK / (name + ".json")).write_text(json.dumps(boxes), "utf8")

    def align(selector, offset=14):
        p.locator(selector).last.evaluate(
            """(e,dy)=>{const s=document.getElementById("scroll");s.scrollTop+=e.getBoundingClientRect().top-s.getBoundingClientRect().top-dy}""",
            offset,
        )

    def submit(key):
        q = CASES[key]
        if q:
            for i in range(1, 7):
                p.fill("#question", q[: round(len(q) * i / 6)])
                snap(key + str(i), question="#question", send="#send")
        else:
            p.set_input_files("#upload", str(capture.ROOT / "tests" / "sample_report.csv"))
            snap("file", tray="#tray", send="#send", box="#composer")
        n = p.locator(".answer").count()
        with p.expect_response(
            lambda res: res.url.endswith("/api/personal/" + ("chat" if q else "attachments")), timeout=95000
        ) as event:
            p.click("#send")
            until = time.monotonic() + 92
            last = ""
            i = 0
            while time.monotonic() < until and p.locator(".answer").count() == n:
                p.wait_for_timeout(340)
                live = p.locator(".pending")
                if live.count():
                    txt = live.all_text_contents()
                    if txt != last:
                        last = txt
                        snap(key + "-progress" + str(i), tool=".pending")
                        i += 1
                else:
                    break
        result = event.value.json()
        assert result.get("success"), result.get("error")
        p.wait_for_selector("#send:enabled")
        p.locator(".answer").nth(n).wait_for()
        clean = {
            k: result[k]
            for k in ("mode", "trace", "answer", "facts", "references", "proposal", "reports")
            if k in result
        }
        (WORK / (key + "-result.json")).write_text(json.dumps(clean, ensure_ascii=False), "utf8")
        print(key, i, result["mode"], result["trace"], result["answer"][:200], flush=True)
        align(".user")
        snap(
            key,
            user=".user",
            step=".steps>summary",
            answer=".answer",
            table=".reading table",
            chart=".weekly",
            plan=".offer",
        )
        if p.locator(".steps").count():
            p.locator(".steps>summary").last.click()
            align(".steps")
            snap(key + "-tools", tools=".steps", answer=".answer")
            p.locator(".steps>summary").last.click()
        return result

    def fresh():
        p.click("#fresh")
        p.wait_for_selector("#welcome")

    if "report" in sys.argv:
        snap("home", box="#composer", add="#attach", brand=".brand")
        submit("report")
        align(".reading")
        snap("values", table=".reading table", note=".reading>small:last-of-type", report=".reading")
        p.click("#libraryNav")
        p.wait_for_selector("#agentBody article")
        snap("library", panel="#agentPanel", last="#agentBody article")
        p.click("#agentClose")
    for key in ("paper", "milk"):
        if key not in sys.argv:
            continue
        if key == "milk":
            fresh()
        response = submit(key)
        for ref in response["references"]:
            if "pubmed.ncbi.nlm.nih.gov" in ref.get("url", ""):
                sources = p.locator(".sources").last
                sources.locator(":scope >summary").click()
                paper = (
                    sources.locator(":scope >details")
                    .filter(has=p.locator('a[href*="pubmed.ncbi.nlm.nih.gov"]'))
                    .first
                )
                paper.locator(":scope >summary").click()
                if paper.locator(".support").count():
                    paper.locator(".support summary").first.click()
                paper.evaluate(
                    """e=>{const s=document.getElementById('scroll');s.scrollTop+=e.getBoundingClientRect().top-s.getBoundingClientRect().top-10}"""
                )
                snap(
                    key + "-evidence",
                    text=".sources[open] >details[open]",
                    quote=".support[open]",
                    link='.sources a[href*="pubmed.ncbi.nlm.nih.gov"]',
                )
                break
    if "plan" in sys.argv:
        fresh()
        snap("new", box="#composer")
        result = submit("plan")
        facts = "#messages>details:has(>.fact):not(.sources)"
        if p.locator(facts).count():
            p.locator(facts + ">summary").last.click()
            align(facts)
            snap("facts", facts=facts)
            p.locator(facts + ">summary").last.click()
        if p.locator(".weekly").count():
            align(".weekly")
            snap("chart", plot=".weekly", offer=".offer")
        if result.get("proposal"):
            align(".offer")
            snap("offer", offer=".offer", accept=".actions button:first-child")
            p.locator(".actions button").first.click()
            p.wait_for_selector("#today")
            p.wait_for_selector("#send:enabled")
            p.wait_for_timeout(500)
            snap("accepted", today="#today", saved=".saved", answer=".answer")
            p.click("#dashboard")
            p.wait_for_selector("#board .strip")
            snap("board", board="#board", plan="#plans article")
    p.close()


if __name__ == "__main__":
    capture.film = film
    capture.run()
