"""从新版界面实录、原声和字幕生成 1080p 成片。预览不改动已发布文件。"""

from functools import lru_cache
import json
import sys
import subprocess
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from scipy.io import wavfile
from dialog_voice import WORK, SCRIPT, wav, voice

ROOT = voice.ROOT
W, H, FPS, SR = 1920, 1080, 25, 48000
CHAPTERS = {
    0: "从一张检验单开始",
    3: "调用工具，对比历史",
    7: "追问与论文溯源",
    10: "个人笔记与睡眠趋势",
    13: "确认计划和回访",
}
BLUE = "#3255e7"
DARK = "#112447"
GREY = "#52678c"
cv2.setNumThreads(4)


def check():
    r, p, s = [
        json.loads((WORK / (k + "-result.json")).read_text("utf8")) for k in ("report", "paper", "plan")
    ]
    assert "+0.4" in str(r["reports"]) and "已加密归档" in str(r["reports"])
    assert "6 篇候选" in str(p["trace"]) and "系统综述" in p["answer"]
    assert any("pubmed.ncbi.nlm.nih.gov" in x["url"] and x.get("support") for x in p["references"])
    assert "临街" in str(s["facts"]) and "14 条" in str(s["trace"])
    assert s["proposal"]["days"] == 7 and "遮光" in s["proposal"]["text"]


def schedule():
    audios = []
    marks = [0]
    captions = []
    for i, text in enumerate(SCRIPT):
        rate, a = wavfile.read(wav(i))
        assert rate == SR
        a = a.astype(np.float32) / 32768
        voiced = np.flatnonzero(abs(a) > 0.008)
        a = a[max(0, voiced[0] - 3000) : voiced[-1] + 5000]
        a *= min(0.86 / np.max(abs(a)), 0.112 / np.sqrt(np.mean(a * a)))
        audios.append(a)
        parts = text.split("|")
        limits = [0]
        # 在预计换句点附近寻找较安静的音节间隙。
        frame = SR // FPS
        power = np.mean(abs(a[: len(a) // frame * frame].reshape(-1, frame)), axis=1)
        for k in range(1, len(parts)):
            goal = len(power) * sum(map(len, parts[:k])) / sum(map(len, parts))
            lo = max(limits[-1] + 21, int(goal - 12))
            hi = min(len(power) - 16, int(goal + 13))
            candidates = np.arange(lo, hi)
            limits.append(int(candidates[np.argmin(power[lo:hi] + 0.002 * np.abs(candidates - goal))]) + 4)
        marks.append(
            marks[-1]
            + int(np.ceil(len(a) / frame))
            + (23 if i == 15 else 12 if i in [0, 1, 6, 9, 12, 14] else 7)
        )
        captions.append(list(zip(limits, parts)))
    return marks, audios, captions


starts, audios, captions = schedule()


def sound():
    audio = np.zeros(starts[-1] * SR // FPS, np.float32)
    for i, a in enumerate(audios):
        where = starts[i] * SR // FPS + 3600
        audio[where : where + len(a)] += a

    def pluck(at, note, amp, length=3.7):
        j = int(SR * at)
        t = np.arange(min(int(SR * length), len(audio) - j)) / SR
        phase = t * 2 * np.pi * 440 * 2 ** ((note - 69) / 12)
        audio[j : j + len(t)] += (
            amp
            * (np.sin(phase) + 0.22 * np.sin(2.002 * phase) + 0.08 * np.sin(3 * phase))
            * np.exp(-5 * t / length)
            * (1 - np.exp(-70 * t))
        )

    # 自制低音量伴奏，章节起点单独提示。
    for k, t in enumerate(np.arange(0, starts[-1] / FPS - 1, 3.2)):
        chord = [(50, 57, 64, 66), (45, 52, 59, 61), (47, 54, 61, 62), (43, 50, 57, 59)][k % 4]
        for j, n in enumerate(chord):
            pluck(t + [0, 0.4, 1.2, 2][j], n, [0.010, 0.006, 0.005, 0.005][j])
    for i in CHAPTERS:
        pluck(starts[i] / FPS, 78, 0.021, 1.1)
        pluck(starts[i] / FPS + 0.16, 81, 0.016, 1)
    audio[-SR:] *= np.linspace(1, 0, SR)
    wavfile.write(WORK / "mix.wav", SR, (np.clip(audio, -0.98, 0.98) * 32767).astype(np.int16))
    chapters = {k: starts[k] / FPS for k in CHAPTERS}
    print("时长", starts[-1] / FPS, "章节", chapters, flush=True)
    (WORK / "cuts.json").write_text(json.dumps([n / FPS for n in starts]))
    chunks = [";FFMETADATA1"]
    for k, j in zip(CHAPTERS, [*list(CHAPTERS)[1:], len(SCRIPT)]):
        chunks += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={starts[k]*40}",
            f"END={starts[j]*40}",
            "title=" + CHAPTERS[k],
        ]
    (WORK / "chapters.txt").write_text("\n".join(chunks) + "\n", "utf8")


@lru_cache(None)
def font(n, bold=False):
    return ImageFont.truetype("C:/Windows/Fonts/" + ("msyhbd.ttc" if bold else "msyh.ttc"), n)


def label(d, x, y, s, n, color=DARK, bold=False, anchor="lm"):
    d.text((x, y), s, font=font(n, bold), fill=color, anchor=anchor)


def bgr(im):
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def svg_assets():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge")
        p = b.new_page(viewport=dict(width=2200, height=1000))
        for name, w, h in [("valley", 1960, 728), ("mark", 148, 148)]:
            s = (ROOT / "compete" / "static" / (name + ".svg")).read_text("utf8")
            p.set_content(f"<style>body{{margin:0}}svg{{width:{w}px;height:{h}px}}</style>" + s)
            p.locator("svg").screenshot(path=WORK / (name + ".png"), omit_background=True)
        b.close()


def logo(im, x, y, size):
    icon = Image.open(WORK / "mark.png").convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    im.paste(icon, (x, y), icon)


@lru_cache(None)
def base():
    a = np.linspace(0, 1, H)[:, None, None]
    ramp = (1 - a) * np.array([249, 251, 255]) + a * np.array([218, 229, 251])
    return Image.fromarray(np.tile(np.uint8(ramp), (1, W, 1)))


@lru_cache(None)
def title(end=False):
    im = base().copy()
    landscape = Image.open(WORK / "valley.png").convert("RGBA")
    im.paste(landscape, (36, 237), landscape)
    d = ImageDraw.Draw(im)
    logo(im, 112, 83, 86)
    label(d, 218, 124, "知安", 47, DARK, True)
    label(d, 1780, 128, "HEALTH   /   AGENT", 26, GREY, True, "rm")
    label(d, 120, 293, "健康对话 Agent" if not end else "知安  ·  健康对话", 100, DARK, True)
    label(d, 126, 424, "从一张检验单开始" if not end else "查阅证据，跟进下一步", 58, BLUE, True)
    label(
        d,
        130,
        545,
        "个人档案     /     医学检索     /     行动计划" if not end else "github.com/zxshm/home-health-qa",
        34,
        DARK,
        True,
    )
    label(
        d,
        130,
        853,
        "虚构档案实操   ·   等待已压缩" if not end else "仅作健康科普演示，不能替代医生诊疗",
        29,
        DARK,
    )
    return bgr(im)


@lru_cache(None)
def hook():
    im = base().copy()
    d = ImageDraw.Draw(im)
    logo(im, 108, 76, 78)
    label(d, 207, 114, "知安   /   健康对话", 38, DARK, True)
    label(d, 1800, 115, "虚构报告   ·   实际操作", 30, GREY, False, "rm")
    label(d, 960, 295, "同一张检验单，两项结果怎么看？", 75, DARK, True, "mm")
    for x, name, n, u, t, color, bg in [
        (174, "空腹血糖", "5.3", "mmol/L", "范围内", "#007267", "#e0f6ee"),
        (984, "糖化血红蛋白", "6.2", "%", "偏高", "#ac501f", "#fff0e4"),
    ]:
        d.rounded_rectangle((x, 425, x + 762, 807), 40, fill="white", outline="#d6e0f4", width=2)
        label(d, x + 65, 518, name, 44, DARK, True)
        label(d, x + 60, 673, n, 127, DARK, True)
        label(d, x + 289, 703, u, 41, GREY)
        d.rounded_rectangle((x + 510, 628, x + 700, 721), 44, fill=bg)
        label(d, x + 605, 672, t, 38, color, True, "mm")
    return bgr(im)


@lru_cache(None)
def layout(ch):
    im = base().copy()
    shadow = Image.new("RGBA", im.size)
    ImageDraw.Draw(shadow).rounded_rectangle((66, 124, 1854, 932), 30, fill=(29, 59, 143, 46))
    im.paste(
        shadow.filter(ImageFilter.GaussianBlur(32)),
        mask=shadow.filter(ImageFilter.GaussianBlur(32)).getchannel("A"),
    )
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((61, 101, 1859, 928), 28, fill="#ffffff")
    logo(im, 71, 21, 58)
    label(d, 147, 49, "知安", 36, DARK, True)
    label(d, 274, 52, CHAPTERS[ch], 33, DARK, True)
    label(d, 1835, 53, "Qwen4 Max     /     虚构档案实操", 27, GREY, False, "rm")
    return bgr(im)


def ease(x):
    x = min(1, max(0, x))
    return x * x * (3 - 2 * x)


@lru_cache(7)
def shot(name):
    return cv2.imdecode(np.fromfile(WORK / (name + ".png"), dtype=np.uint8), 1)


# 取景坐标为网页逻辑像素，保留屏幕原比例。相邻镜头按真实操作次序剪辑。
# 每镜给出开始比例、画面、取景中心和宽度、可选结束位置、强调框及点击点。
def take(name, x, y, w, end=None, focus=None, click=None):
    return name, (x, y, w), end or (x, y, w), focus, click


def typein(k, y):
    return [
        (j * 0.076, take(k + str(j + 1), 751, y, 946, click=(1139, y + 61) if j == 5 else None))
        for j in range(6)
    ]


def progress(k, indices, x, y, w):
    return [(j / len(indices), take(k + "-progress" + str(n), x, y, w)) for j, n in enumerate(indices)]


CUTS = [
    [(0, take("hook", 0, 0, 0))],
    [(0, take("title", 0, 0, 0))],
    [
        (0, take("home", 628, 353, 1256, (714, 370, 1004), click=(394, 414))),
        (0.39, take("file", 752, 364, 965, focus=(337, 282, 823, 83), click=(1139, 457))),
    ],
    [(a * 0.44, b) for a, b in progress("report", [0, 1, 2, 3, 5, 7], 748, 332, 957)]
    + [(0.44, take("report-tools", 753, 278, 960, (734, 266, 914), focus=(337, 202, 473, 98)))],
    [(0, take("values", 753, 242, 954, (752, 234, 907), focus=(332, 211, 838, 43)))],
    [(0, take("report", 752, 357, 978, (752, 326, 934), focus=(318, 235, 870, 101)))],
    [
        (0, take("values", 751, 306, 926, focus=(321, 352, 560, 76))),
        (0.5, take("library", 628, 438, 825, (629, 414, 718), focus=(340, 367, 575, 148))),
    ],
    typein("paper", 663),
    [(a * 0.41, b) for a, b in progress("paper", [0, 1, 2, 3, 4, 5, 6], 752, 502, 972)]
    + [(0.41, take("paper-tools", 753, 287, 965, (752, 286, 935), focus=(340, 181, 478, 88)))],
    [
        (0, take("paper", 751, 343, 972, click=(435, 521))),
        (0.28, take("paper-evidence", 752, 312, 955, (752, 289, 915), focus=(332, 202, 840, 176))),
    ],
    typein("plan", 356) + [(0.78, take("plan-progress1", 722, 275, 990))],
    [(a * 0.33, b) for a, b in progress("plan", [1, 2, 3, 4, 5, 6, 7], 752, 289, 947)]
    + [
        (0.33, take("plan-tools", 750, 263, 951, focus=(341, 145, 494, 96))),
        (0.62, take("facts", 750, 217, 955, (748, 220, 927), focus=(333, 121, 824, 40))),
    ],
    [(0, take("chart", 753, 345, 962, (752, 343, 910), focus=(333, 271, 838, 200)))],
    [
        (0, take("plan", 750, 283, 957, focus=(321, 236, 860, 100))),
        (0.43, take("offer", 752, 354, 974, (746, 385, 930), focus=(333, 353, 843, 65))),
    ],
    [
        (0, take("offer", 746, 385, 930, click=(379, 488))),
        (0.24, take("accepted", 744, 415, 945, focus=(319, 427, 862, 75))),
        (0.59, take("board", 629, 620, 765, (628, 635, 716), focus=(308, 553, 639, 201))),
    ],
    [(0, take("end", 0, 0, 0))],
]


@lru_cache(None)
def mask():
    m = Image.new("L", (1780, 808))
    ImageDraw.Draw(m).rounded_rectangle((0, 0, 1779, 807), 20, fill=255)
    return np.asarray(m)


@lru_cache(None)
def subtitle(s):
    im = Image.new("RGB", (1920, 135), "#112447")
    d = ImageDraw.Draw(im)
    label(d, 960, 64, s, 45, "white", True, "mm")
    return bgr(im)


def compose(i, j):
    length = starts[i + 1] - starts[i]
    pos = j / length
    shots = CUTS[i]
    k = max(n for n, (when, _) in enumerate(shots) if when <= pos)
    start, (name, a, b, focus, click) = shots[k]
    end = shots[k + 1][0] if k + 1 < len(shots) else 1
    t = (pos - start) / (end - start)
    ch = max(n for n in CHAPTERS if n <= i)
    if name in ("hook", "title", "end"):
        src = hook() if name == "hook" else title(name == "end")
        z = 1 + 0.022 * ease(t)
        if name == "hook" and t < 0.39:
            # 按旁白次序带出两项结果。
            src = src.copy()
            window = src[415:820, 975:1756]
            back = bgr(base())[415:820, 975:1756]
            mix = 0.15 + 0.85 * ease((t - 0.18) / 0.19)
            cv2.addWeighted(window, mix, back, 1 - mix, 0, window)
        out = cv2.warpAffine(src, np.float32([[z, 0, 960 * (1 - z)], [0, z, 520 * (1 - z)]]), (W, H))
    else:
        out = layout(ch).copy()
        cx, cy, width = [v + (u - v) * ease(t) for v, u in zip(a, b)]
        z = 1780 / width
        ax = max(0, min(1256 - width, cx - width / 2))
        ay = max(0, min(835 - 808 / z, cy - 404 / z))
        view = cv2.warpAffine(
            shot(name),
            np.float32([[z / 2, 0, -ax * z], [0, z / 2, -ay * z]]),
            (1780, 808),
            borderMode=cv2.BORDER_REPLICATE,
        )

        def pt(x, y):
            return round((x - ax) * z), round((y - ay) * z)

        if focus and t > 0.06:
            x, y, w, h = focus
            lo, hi = pt(x, y), pt(x + w, y + h)
            alpha = 0.8 * ease((t - 0.06) * 6) * ease((1 - t) * 10)
            fill = view.copy()
            cv2.rectangle(fill, lo, hi, (240, 195, 120), -1)
            cv2.addWeighted(fill, 0.10 * alpha, view, 1 - 0.10 * alpha, 0, view)
            blue = (230, 95, 39)
            for x1, y1, x2, y2 in [
                (lo[0], lo[1], hi[0], lo[1]),
                (lo[0], hi[1], hi[0], hi[1]),
                (lo[0], lo[1], lo[0], hi[1]),
                (hi[0], lo[1], hi[0], hi[1]),
            ]:
                cv2.line(view, (x1, y1), (x2, y2), blue, 2, cv2.LINE_AA)
        if click:
            x, y = pt(*click)
            f = ease((t - 0.08) / 0.64)
            x += round((1 - f) * 100)
            y += round((1 - f) * 55)
            if t > 0.71:
                cv2.circle(
                    view, (x, y), int(6 + 33 * ease((t - 0.71) / 0.29)), (255, 169, 87), 3, cv2.LINE_AA
                )
            arrow = np.int32(
                [
                    [x, y],
                    [x + 4, y + 40],
                    [x + 14, y + 29],
                    [x + 23, y + 45],
                    [x + 30, y + 41],
                    [x + 22, y + 25],
                    [x + 36, y + 23],
                ]
            )
            cv2.fillPoly(view, [arrow], (57, 36, 17), cv2.LINE_AA)
            cv2.polylines(view, [arrow], True, (255, 255, 255), 3, cv2.LINE_AA)
        cv2.copyTo(view, mask(), out[110:918, 70:1850])
    caption = next(s for fr, s in reversed(captions[i]) if fr <= j).rstrip("，。")
    out[945:] = subtitle(caption)
    progress_x = round(W * (starts[i] + j + 1) / starts[-1])
    out[1072:, :progress_x] = (247, 199, 114)
    for v in list(CHAPTERS)[1:]:
        x = round(W * starts[v] / starts[-1])
        out[1072:, x - 4 : x + 4] = (71, 36, 17)
    return out


def save(path, frame, quality=92):
    Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).save(path, quality=quality)


def preview():
    for i in [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]:
        f = compose(i, int((starts[i + 1] - starts[i]) * 0.70))
        save(WORK / f"preview{i}.jpg", cv2.resize(f, (960, 540), interpolation=cv2.INTER_AREA))
    save(WORK / "poster.webp", title(), 96)


def render():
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
        "-framerate",
        str(FPS),
        "-i",
        "pipe:0",
        "-i",
        str(WORK / "mix.wav"),
        "-i",
        str(WORK / "chapters.txt"),
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-map_chapters",
        "2",
        "-metadata",
        "title=知安 · 从一张检验单开始",
        "-c:v",
        "libx264",
        "-crf",
        "18",
        "-preset",
        "medium",
        "-g",
        "50",
        "-pix_fmt",
        "yuv420p",
        "-threads",
        "8",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        str(WORK / "dialog.mp4"),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        prev = None
        for i in range(len(CUTS)):
            for j in range(starts[i + 1] - starts[i]):
                f = compose(i, j)
                if prev is not None and j < 6:
                    f = cv2.addWeighted(prev, 1 - ease((j + 1) / 6), f, ease((j + 1) / 6), 0)
                proc.stdin.write(memoryview(f))
            prev = f
            print("完成镜头", i, flush=True)
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("视频编码失败")


if __name__ == "__main__":
    check()
    sound()
    if not (WORK / "valley.png").exists():
        svg_assets()
    preview()
    if "--render" in sys.argv:
        render()
