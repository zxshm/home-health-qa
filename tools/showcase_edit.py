"""按本次实拍的文本长度与元素位置剪辑。重新拍摄后须复查模型原文、时间线和取景。"""

from functools import lru_cache
import json
import subprocess
import sys
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from showcase_voice import ROOT, WORK, SR, LINES, wav
from scipy.io import wavfile

FPS = 25
W, H = 1920, 1080
X, Y, A, B = 80, 122, 1760, 814
cv2.setNumThreads(6)

chapters = {1: "建立档案", 6: "自主查证", 13: "计划回访", 19: "报告对比", 21: "用药核对", 24: "就诊小结"}
titles = [
    "私人健康助手",
    "从一次咨询开始",
    "一次设置，按需查阅",
    "导入并核对记录",
    "从对话中提取习惯",
    "记忆可以逐条撤销",
    "换个对话继续问",
    "实时工具调用",
    "展开查询过程",
    "两周睡眠对比",
    "本地知识库与来源",
    "结合个人情况回答",
    "追问关键信息",
    "把建议变成行动",
    "确认计划与打卡",
    "到期后主动询问",
    "说出遇到的困难",
    "草稿未通过核验",
    "调整计划并确认",
    "本机识别报告",
    "对照既往记录",
    "核对后写入档案",
    "查到在用药物",
    "追溯药品标签",
    "整理就诊小结",
    "私人健康助手",
]
notes = {
    7: "实录加速",
    8: "Qwen4 Max  ·  工具调用",
    9: "本机计算",
    10: "RAG  ·  3 条来源",
    15: "模拟时间  ·  3 天后",
    16: "模拟时间  ·  3 天后",
    17: "回退至本地建议",
    19: "本机 OCR",
    20: "未自动入档",
    22: "本地药品索引",
    23: "非完整相互作用库",
    24: "本人自述  ·  待核实",
}


# 每一镜按画面中心、可见宽度取景，另设结束时的位置、指示区域、点击坐标。
def s(name, cam, end=None, mark=None, click=None):
    return name, cam, end or cam, mark, click


def typing(k, y=385):
    return [
        (
            j * 0.09,
            s(
                k + "-type" + str(j + 1),
                (450, y, 884),
                click=(807, 407 if y == 385 else 724) if j == 4 else None,
            ),
        )
        for j in range(5)
    ]


shots = [
    [(0, s("open", None))],
    [
        (0, s("home", (568, 263, 1136), (568, 270, 1136))),
        (0.65, s("new", (568, 416, 950), (568, 416, 908), click=(768, 519))),
    ],
    [
        (0, s("options", (568, 326, 1040), (568, 410, 973), (330, 205, 475, 55))),
        (0.50, s("options", (568, 425, 917), (568, 441, 880), (337, 324, 460, 123), (543, 582))),
    ],
    [
        (0, s("records", (349, 555, 697), click=(248, 653))),
        (0.26, s("rows", (566, 263, 1132), (566, 334, 1132))),
        (0.53, s("verified", (514, 353, 1010), click=(98, 456))),
        (0.8, s("table", (539, 246, 1062))),
    ],
    typing("memo") + [(0.57, s("memo", (450, 204, 890), (450, 262, 873), (387, 102, 468, 58)))],
    [(0, s("memo", (450, 321, 881), (386, 340, 753), (50, 257, 240, 228)))],
    [(0, s("reset", (450, 208, 900), click=(100, 118)))]
    + [(0.22 + t * 1.22, sc) for t, sc in typing("sleep")]
    + [(0.86, s("sleep-wait1", (450, 203, 873)))],
    [
        (j / 6, s("sleep-wait" + str(v), (450, 203, 873), mark=(44, 169, 448, 51)))
        for j, v in enumerate((2, 4, 5, 6, 7, 8))
    ],
    [
        (0, s("sleep", (450, 203, 873), click=(110, 209))),
        (0.16, s("tools", (450, 234, 873), (293, 296, 571), (47, 216, 397, 143))),
        (0.80, s("facts", (450, 240, 873), (450, 263, 867), (60, 338, 671, 58))),
    ],
    [
        (0, s("chart", (450, 321, 885), (450, 301, 855), (60, 278, 386, 132))),
        (0.49, s("chart", (450, 301, 855), (450, 303, 864), (450, 278, 389, 132))),
    ],
    [
        (0, s("facts", (450, 387, 893), click=(129, 426))),
        (0.23, s("rag", (450, 266, 880), (450, 251, 849), (48, 89, 787, 292))),
        (0.68, s("rag", (450, 251, 849), (415, 252, 826), (61, 220, 133, 27))),
    ],
    [(0, s("reply", (450, 215, 878), (450, 259, 840), (46, 195, 808, 103)))],
    [(0, s("reply", (450, 327, 874), (450, 353, 863), (43, 422, 814, 81)))],
    [
        (0, s("plan", (450, 232, 895), (450, 395, 878))),
        (0.45, s("plan", (450, 395, 878), (450, 430, 844), (54, 369, 791, 204))),
    ],
    [
        (0, s("plan", (450, 430, 844), click=(106, 540))),
        (0.21, s("accepted", (450, 454, 879))),
        (0.46, s("check-type5", (450, 613, 863), click=(807, 725))),
        (0.63, s("check", (450, 439, 873))),
        (0.81, s("board", (450, 622, 834), (450, 636, 830))),
    ],
    [(0, s("due", (450, 207, 896), (450, 200, 849), (54, 157, 790, 187), (105, 305)))],
    [(j * 0.081, sc) for j, (_, sc) in enumerate(typing("feedback", 639))]
    + [(0.54, s("feedback-wait2", (450, 325, 878)))],
    [
        (0, s("feedback", (450, 316, 894), (450, 347, 852), (47, 308, 785, 84))),
        (0.56, s("replan", (450, 347, 852), (450, 422, 842), (51, 401, 795, 159))),
    ],
    [
        (0, s("replan", (450, 422, 842), click=(106, 524))),
        (0.56, s("changed", (450, 419, 851), (450, 441, 851), (48, 532, 735, 52))),
    ],
    [
        (0, s("attach", (450, 421, 823), click=(337, 431))),
        (0.22, s("sample", (207, 40, 415))),
        (0.39, s("ocr", (450, 358, 848), (450, 468, 846), (209, 431, 482, 111), (264, 600))),
        (0.81, s("filled", (450, 633, 870), click=(807, 725))),
    ],
    [(0, s("report", (450, 377, 893), (450, 393, 862), (46, 365, 491, 39)))],
    [
        (0, s("medical-type5", (450, 629, 865), click=(807, 725))),
        (0.24, s("conditions", (450, 413, 881), (450, 454, 850), (62, 394, 458, 120), (104, 541))),
        (0.77, s("confirmed", (450, 402, 861))),
    ],
    [
        (0, s("drug-type5", (450, 629, 861), click=(807, 725))),
        (0.28, s("drug", (450, 304, 898), (450, 340, 858), (43, 289, 811, 113))),
    ],
    [
        (0, s("label", (450, 394, 863), (440, 457, 871), (50, 418, 793, 165))),
        (0.62, s("drug", (450, 395, 881), (450, 420, 863), (47, 396, 800, 75))),
    ],
    [
        (0, s("brief-type5", (450, 634, 857), click=(807, 725))),
        (0.21, s("brief", (450, 331, 880), (450, 404, 876))),
        (0.43, s("visit", (450, 373, 876), (450, 417, 853))),
        (0.7, s("end", (450, 333, 862), (450, 360, 875))),
    ],
    [(0, s("close", None))],
]


def clamp(x):
    return min(1, max(0, x))


def ease(x):
    u = clamp(x)
    return u * u * (3 - 2 * u)


def schedule():
    seq = []
    starts = [0]
    for i in range(len(LINES)):
        sr, a = wavfile.read(wav(i))
        assert sr == SR
        a = a.astype(np.float32) / 32768
        hit = np.flatnonzero(abs(a) > 0.005)
        a = a[max(0, hit[0] - 2800) : hit[-1] + 4800]
        a *= min(0.86 / np.max(abs(a)), 0.102 / np.sqrt(np.mean(a * a)))
        seq.append(a)
        starts.append(
            starts[-1]
            + int(np.ceil((len(a) / SR + (0.65 if i in [0, 5, 12, 14, 18, 20, 23, 25] else 0.34)) * FPS))
        )
    return starts, seq


starts, seq = schedule()


def sound():
    out = np.zeros(starts[-1] * SR // FPS, np.float32)
    for i, a in enumerate(seq):
        j = starts[i] * SR // FPS + 6000
        out[j : j + len(a)] += a

    # 自制轻柔的琴音与点击声，远低于人声。
    def tone(at, f, d, g):
        x = int(at * SR)
        t = np.arange(min(int(SR * d), len(out) - x)) / SR
        y = t * f * 2 * np.pi
        out[x : x + len(t)] += (
            g
            * (np.sin(y) + 0.27 * np.sin(2.003 * y) + 0.08 * np.sin(y * 3))
            * np.exp(-5 * t / d)
            * (1 - np.exp(-t * 95))
        )

    chords = [(50, 57, 64, 66, 69), (47, 54, 62, 69, 73), (43, 50, 59, 62, 69), (45, 52, 59, 62, 64)]
    for i, at in enumerate(np.arange(0, len(out) / SR, 3.6)):
        for j, n in enumerate(chords[i % 4]):
            tone(
                at + [0, 0.6, 1.2, 2.4, 2.7][j],
                440 * 2 ** ((n - 69) / 12),
                4.4,
                0.008 if j < 3 else 0.004,
            )
    for i, items in enumerate(shots):
        for k, (at, item) in enumerate(items):
            if item[-1]:
                end = items[k + 1][0] if k + 1 < len(items) else 1
                t = (starts[i] + (starts[i + 1] - starts[i]) * (at + (end - at) * 0.82)) / FPS
                tone(t, 960, 0.075, 0.027)
                tone(t + 0.04, 680, 0.08, 0.016)
    out[-24000:] *= np.linspace(1, 0, 24000)
    wavfile.write(WORK / "mix.wav", SR, (np.clip(out, -0.99, 0.99) * 32767).astype(np.int16))
    print("时长", starts[-1] / FPS, "章节", [(starts[i] / FPS, v) for i, v in chapters.items()])
    (WORK / "timeline.json").write_text(json.dumps([v / FPS for v in starts]))


@lru_cache(None)
def font(n, kind="normal"):
    face = {
        "normal": "msyh.ttc",
        "bold": "msyhbd.ttc",
        "song": "STZHONGS.TTF",
        "num": "bahnschrift.ttf",
    }[kind]
    return ImageFont.truetype("C:/Windows/Fonts/" + face, n)


def tx(d, x, y, t, n, c, kind="normal", anchor="lm"):
    d.text((x, y), t, font=font(n, kind), fill=c, anchor=anchor)


def bgr(im):
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)


def assets():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge")
        p = b.new_page(viewport={"width": 1920, "height": 1080})
        for nm, w, h in [("lakeside", 1510, 604), ("mark", 150, 150)]:
            svg = (ROOT / "compete/static" / (nm + ".svg")).read_text("utf8")
            p.set_content("<style>body{margin:0}svg{width:%spx;height:%spx}</style>" % (w, h) + svg)
            p.locator("svg").screenshot(path=str(WORK / (nm + ".png")), omit_background=True)
        b.close()


def logo(im, x, y, size):
    sign = Image.open(WORK / "mark.png").convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    im.paste(sign, (x, y), sign)


@lru_cache(3)
def cover(last):
    im = Image.new("RGB", (W, H), "#fcfbf5")
    d = ImageDraw.Draw(im)
    lake = (
        Image.open(WORK / "lakeside.png").convert("RGBA").resize((1260, 504), Image.Resampling.LANCZOS)
    )
    im.paste(lake, (825, 273), lake)
    logo(im, 128, 95, 82)
    tx(d, 230, 133, "居家健康", 42, "#1b5243", "bold")
    tx(d, 1780, 133, "Qwen4 Max   /   Agent", 37, "#225548", "num", "rm")
    d.line((140, 219, 1780, 219), "#b8ccc0", 2)
    tx(d, 136, 332, "就诊前的准备" if last else "实机演示  ·  虚构档案", 35, "#477867", "bold")
    tx(d, 126, 466, "私人健康助手", 108, "#153d34", "song")
    tx(d, 139, 604, "带着变化，去见医生。" if last else "上课总犯困，和咖啡有关吗？", 48, "#255e50")
    d.rounded_rectangle((141, 705, 244, 711), 3, "#e78b55")
    tx(
        d,
        140,
        806,
        "仅供健康科普与记录，不能替代诊疗。" if last else "查阅记录   /   检索资料   /   跟进计划",
        33,
        "#527367",
    )
    return bgr(im)


@lru_cache(3)
def panel(i):
    im = Image.new("RGB", (W, H), "#102f2c")
    d = ImageDraw.Draw(im)
    group = sum(j <= i for j in chapters)
    tx(d, 78, 60, "%02d" % group, 43, "#ffc08d", "num")
    tx(d, 148, 59, titles[i], 40, "#fffdf5", "bold")
    tx(d, 890, 60, notes.get(i, "虚构档案  ·  操作剪辑"), 26, "#bed7ce", "normal", "rm")
    for j, t in enumerate(chapters.values()):
        x = 977 + 149 * j
        tx(
            d,
            x,
            60,
            t,
            28,
            ("#f9f6ed" if group == j + 1 else "#93b4aa"),
            "bold" if group == j + 1 else "normal",
        )
        if group == j + 1:
            d.rounded_rectangle((x, 91, x + 109, 95), 2, "#f4ad75")
    return bgr(im)


@lru_cache(5)
def src(k):
    return bgr(Image.open(WORK / (k + ".png")).convert("RGB"))


def clip(item, u):
    k, cam, target, mark, click = item
    if k in ("open", "close"):
        bg = cover(k == "close")
        z = 1 + 0.018 * ease(u)
        return cv2.warpAffine(bg, cv2.getRotationMatrix2D((960, 540), 0, z), (W, H))
    raw = src(k)
    cx, cy, w = [a + ease((u - 0.06) / 0.88) * (b - a) for a, b in zip(cam, target)]
    scale = A / w
    ox = A * 0.5 - cx * scale
    oy = B * 0.5 - cy * scale
    mat = np.array([[scale * 0.5, 0, ox], [0, scale * 0.5, oy]])
    frame = cv2.warpAffine(raw, mat, (A, B), borderMode=cv2.BORDER_REPLICATE)

    def pt(x, y):
        return round(ox + x * scale), round(oy + y * scale)

    if mark:
        x, y, r, h = mark
        x1, y1 = pt(x, y)
        x2, y2 = pt(x + r, y + h)
        alpha = ease(u * 7) * ease((1 - u) * 7)
        if x1 > 2 and x2 < A - 2 and y1 > 2 and y2 < B - 2:
            end = frame[y1:y2, x1:x2]
            temp = end.copy()
            cv2.rectangle(temp, (0, 0), (x2 - x1 - 1, y2 - y1 - 1), (63, 135, 228), 5, cv2.LINE_AA)
            cv2.addWeighted(temp, alpha * 0.85, end, 1 - alpha * 0.85, 0, end)
    if click:
        m = ease((u - 0.10) / 0.67)
        a, b = pt(*click)
        a += round((1 - m) * (150 if a < A * 0.6 else -202))
        b += round((1 - m) * (80 if b < B * 0.6 else -82) - 35 * np.sin(m * np.pi))
        if u > 0.76:
            f = (u - 0.76) / 0.24
            cv2.circle(frame, (a, b), round(15 + 36 * f), (55, 148, 235), 3, cv2.LINE_AA)
        pts = np.int32([[0, 0], [1, 38], [11, 29], [20, 47], [28, 43], [20, 26], [33, 26]]) + np.int32(
            [a, b]
        )
        cv2.fillPoly(frame, [pts], (39, 45, 30), cv2.LINE_AA)
        cv2.polylines(frame, [pts], True, (255, 255, 255), 2, cv2.LINE_AA)
    return frame


def subtitle_lines(i):
    text = LINES[i]
    parts = []
    cut = 0
    while len(text) - cut > 22:
        opts = [j for j in range(cut + 8, min(cut + 25, len(text) - 4)) if text[j - 1] in "，。？"]
        split = (
            min(opts, key=lambda j: abs(j - cut - min(18, (len(text) - cut) / 2))) if opts else cut + 19
        )
        parts.append((cut, text[cut:split]))
        cut = split
    parts.append((cut, text[cut:]))
    a = seq[i]
    volume = np.mean(abs(a[: len(a) // 480 * 480].reshape(-1, 480)), axis=1)
    smooth = np.convolve(volume, np.ones(8) / 8, "same")
    times = []
    for n, t in parts:
        pred = len(volume) * n / len(text)
        # 就近寻找配音停顿，避免在词语中间切字幕。
        at = np.argmin(smooth * 190 + ((np.arange(len(volume)) - pred) / 30) ** 2) if n else 0
        times.append((at * 0.01 + 0.125 if at else 0, t.rstrip("，。")))
    return times


subtitles = [subtitle_lines(i) for i in range(len(LINES))]


@lru_cache(10)
def bar(t, light):
    im = Image.new("RGB", (W, 144), "#fcfbf5" if light else "#102f2c")
    d = ImageDraw.Draw(im)
    tx(d, 960, 63, t, 46, "#184337" if light else "#fffef8", "bold", "mm")
    return bgr(im)


def compose(i, j):
    a = shots[i]
    duration = (starts[i + 1] - starts[i]) / FPS
    sec = j / FPS
    u = sec / duration
    k = max(p for p, (st, item) in enumerate(a) if st <= u)
    st, item = a[k]
    length = (a[k + 1][0] if k + 1 < len(a) else 1) - st
    cropped = clip(item, (u - st) / length)
    is_cover = i in (0, 25)
    if is_cover:
        frame = cropped
    else:
        frame = panel(i).copy()
        frame[Y : Y + B, X : X + A] = cropped
    txt = next(t for t0, t in reversed(subtitles[i]) if sec >= t0)
    frame[936:] = bar(txt, is_cover)
    width = round(W * (starts[i] + j) / starts[-1])
    frame[-6:, :width] = (119, 175, 242)
    return frame


def preview():
    for n in (0, 13):
        out = np.zeros((5 * 306, 3 * 544, 3), np.uint8)
        for q in range(13):
            i = n + q
            img = compose(i, int((starts[i + 1] - starts[i]) * 0.56))
            x, y = q % 3 * 544, q // 3 * 306
            out[y : y + 304, x : x + 540] = cv2.resize(img, (540, 304), interpolation=cv2.INTER_AREA)
        Image.fromarray(out[:, :, ::-1]).save(WORK / ("sheet%d.jpg" % n), quality=93)
    for i, subs in enumerate(subtitles):
        print(i, subs)


def render():
    raw = json.loads((WORK / "results.json").read_text("utf8"))
    assert raw["delay"] == 3 and len(raw["sleep"]["references"]) == 3
    assert "14 条" in str(raw["sleep"]["trace"]) and "本地行动建议" in str(raw["feedback"]["trace"])
    assert "出血" in raw["drug"]["answer"] and "+7 U/L" in raw["report"]["answer"]
    sound()
    # 将章节随成片一起写入，播放器可以直接读取。
    marks = {0: "私人健康助手", **chapters}
    mm = [";FFMETADATA1"]
    for i, j in zip(marks, [*list(marks)[1:], len(shots)]):
        mm += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={starts[i]*1000//FPS}",
            f"END={starts[j]*1000//FPS}",
            f"title={marks[i]}",
        ]
    (WORK / "chapters.txt").write_text(chr(10).join(mm) + chr(10), "utf8")
    dest = ROOT / "docs" / "health-agent-qwen4.mp4"
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        "1920x1080",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-i",
        str(WORK / "mix.wav"),
        "-i",
        str(WORK / "chapters.txt"),
        "-map_chapters",
        "2",
        "-c:v",
        "libx264",
        "-threads",
        "8",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-g",
        "50",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        "-metadata",
        "title=私人健康助手 · Qwen4 Max 全流程演示",
        str(dest),
    ]
    prev = None
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as p:
        for i in range(len(shots)):
            print(i, titles[i], flush=True)
            for j in range(starts[i + 1] - starts[i]):
                frame = compose(i, j)
                if prev is not None and j < 5:
                    frame = cv2.addWeighted(prev, 1 - ease((j + 1) / 5), frame, ease((j + 1) / 5), 0)
                p.stdin.write(memoryview(frame))
            prev = frame
        p.stdin.close()
        if p.wait():
            raise SystemExit("编码失败")
    print(dest.stat().st_size)


if __name__ == "__main__":
    if not all((WORK / f"{asset}.png").exists() for asset in ["mark", "lakeside"]):
        assets()
    preview() if "--preview" in sys.argv else render()
