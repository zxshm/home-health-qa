"""用无登录浏览器检查离线作品页或 GitHub Pages 的画面、声音和章节。"""

import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://zxshm.github.io/home-health-qa/"
CHAPTERS = [0, 21.8, 30.2, 38.4, 57.6, 76]
PARTS = ["start", "remind", "due", "archive", "trend", "future"]


def run(live=False, url=None):
    out = ROOT / "build" / "pulse"
    out.mkdir(exist_ok=True, parents=True)
    prefix = "live" if live else "local"
    url = url or (SITE if live else (ROOT / "docs/health-agent.html").as_uri())
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        for width, height in [(1440, 900), (390, 844)]:
            mobile = width == 390
            p = browser.new_page(
                viewport=dict(width=width, height=height),
                locale="zh-CN",
                is_mobile=mobile,
                has_touch=mobile,
            )
            errors = []
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.goto(url + ("#due" if mobile else ""), wait_until="domcontentloaded", timeout=55000)
            p.wait_for_selector('button[data-start="30.2"]')
            player = p.locator("video")
            p.wait_for_function(
                "document.querySelector('video').readyState>=1 || document.querySelector('video').error",
                timeout=60000,
            )
            assert p.locator("#issue").is_hidden(), "播放器加载失败"
            assert p.locator("#cover").is_visible()
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert p.evaluate(
                """async()=>{const im=new Image();im.src=document.querySelector('video').poster
                         await im.decode();return im.naturalWidth===1920&&im.naturalHeight===1080}"""
            )
            p.screenshot(path=out / f"{prefix}-{width}.png", full_page=True)
            buttons = p.locator("button[data-start]").all()
            assert [float(b.get_attribute("data-start")) for b in buttons] == CHAPTERS
            assert [b.get_attribute("data-part") for b in buttons] == PARTS
            assert "尚未上线" in p.locator("aside").text_content()
            start = CHAPTERS[2 if mobile else 0]
            info = player.evaluate(
                "v=>[v.videoWidth,v.videoHeight,v.duration,v.muted,v.currentSrc.split('/').pop()]"
            )
            print(prefix, width, info, flush=True)
            assert info[:2] == [1920, 1080] and abs(info[2] - 89.4) < 0.06 and not info[3]
            assert "pulse1" in info[4]

            def moving(t):
                p.wait_for_function(
                    """t=>{const v=document.querySelector('video')
                   return !v.paused&&!v.seeking&&!v.error&&v.readyState>=2&&v.currentTime>t+.61&&v.currentTime<t+5}""",
                    arg=t,
                    timeout=55000,
                )
                assert p.locator("[aria-current=true]").get_attribute("data-start") == str(t)
                assert player.evaluate("v=>v.getVideoPlaybackQuality().totalVideoFrames>0")

            if mobile:
                p.tap("#cover")
            else:
                p.locator("#cover").press("Enter")
            moving(start)
            print("从封面播放", start, flush=True)
            for i in ([5, 0, 1, 2, 3, 4] if mobile else [1, 2, 3, 4, 5, 0]):
                before = player.evaluate("v=>v.getVideoPlaybackQuality().totalVideoFrames")
                btn = buttons[i]
                if mobile:
                    btn.tap()
                else:
                    btn.click()
                moving(CHAPTERS[i])
                after = player.evaluate("v=>v.getVideoPlaybackQuality().totalVideoFrames")
                assert after > before
                if i in (2, 3, 5):
                    player.evaluate("v => v.pause()")
                    player.evaluate("v => {v.currentTime += 2.3}")
                    p.wait_for_function("!document.querySelector('video').seeking")
                    p.mouse.move(1, 1)
                    p.screenshot(path=out / f"{prefix}-{PARTS[i]}-{width}.png")
                print("章节通过", CHAPTERS[i], btn.locator("b").inner_text(), after - before, flush=True)
            audio = player.evaluate("v=>[v.webkitAudioDecodedByteCount,v.webkitVideoDecodedByteCount]")
            print("音频和视频解码字节", audio, flush=True)
            assert all(x and x > 0 for x in audio)
            player.evaluate("v=>v.currentTime=v.duration-.9")
            p.wait_for_function("document.querySelector('video').ended", timeout=45000)
            p.wait_for_selector("#cover:visible")
            p.click("#cover")
            moving(0)
            player.evaluate("v=>v.pause()")
            p.locator("summary").click()
            assert p.locator("aside a").count() == 2
            assert not errors, errors
            if not mobile:
                for w in [320, 360, 430, 768, 991, 1024, 1280, 1920]:
                    p.set_viewport_size(dict(width=w, height=880))
                    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"), w
            p.close()
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--url")
    args = parser.parse_args()
    run(args.live, args.url)
