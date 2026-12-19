"""独立无登录浏览器验收本地或已发布的分章播放器，确认所有章节实际出画。"""

import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://zxshm.github.io/home-health-qa/"


def run(live):
    out = ROOT / "build" / "dialog"
    out.mkdir(parents=True, exist_ok=True)
    url = SITE if live else (ROOT / "docs/health-agent.html").as_uri()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport=dict(width=1440, height=900))
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_selector('button[data-start="39.96"]')
        for width, height in [(1440, 900), (390, 844)]:
            page.set_viewport_size(dict(width=width, height=height))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.screenshot(path=out / f"site-{width}.jpg", full_page=True)
        page.set_viewport_size(dict(width=1440, height=900))
        player = page.locator("video")
        page.click("#cover")
        page.wait_for_function("document.querySelector('video').currentTime>.35", timeout=45000)
        meta = player.evaluate("v=>[v.videoWidth,v.videoHeight,v.duration,v.muted]")
        print("视频参数", meta, flush=True)
        assert meta[:2] == [1920, 1080] and abs(meta[2] - 99.08) < 0.1 and not meta[3]
        assert page.locator("nav button").count() == 5
        for item in page.locator("nav button").all():
            sec = float(item.get_attribute("data-start"))
            item.click()
            page.wait_for_function(
                """s=>{const v=document.querySelector('video')
            return v.currentTime>s+.34 && v.currentTime<s+4 && v.readyState>=2 && !v.paused && !v.seeking && !v.error}""",
                arg=sec,
                timeout=55000,
            )
            assert item.get_attribute("aria-current") == "true"
            print("播放通过", sec, item.locator("b").inner_text(), flush=True)
        browser.close()


if __name__ == "__main__":
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument("--live", action="store_true")
    run(opts.parse_args().live)
