"""演示旁白按镜头合成，密钥只交给本机凭据客户端和语音接口。"""

import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import wave
import requests

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "build" / "showcase4"
SR = 48000
LINES = [
    "最近上课总犯困，是因为睡得少，还是晚上那杯咖啡？",
    "我们用一份虚构档案，看看私人健康助手怎么回答。",
    "第一次使用，选好私人助手模式，允许它记住日常习惯，安排回访。",
    "把两周的睡眠记录和一次化验结果导进来，核对后保存。",
    "再随口说一句，最近是考试周，我晚上九点喝咖啡，经常复习到凌晨。",
    "这句话被拆成了三条记忆，每一条都能单独撤销。",
    "现在新开一段对话。我只问，上课总犯困，能帮我定个睡眠计划吗？",
    "没提咖啡，也没指定要查哪些资料。看这里，千问已经开始调工具了。",
    "展开查询过程。它先找回三条记忆，查到十四条睡眠记录，再调用本机工具比较两周的变化。",
    "前一周平均睡七小时，这一周只有六小时。每天睡了多久，在图里都能核对。",
    "建议的依据呢？本地知识库找到了三条科普。点开第一条，就能看到睡眠日记该记什么，还能跳转到原文。",
    "助手把少睡的这一小时，和晚上喝咖啡的习惯联系起来，又追问了一句。",
    "上课时只是觉得累，还是会不知不觉睡着？如果经常睡着，就该就医查找原因。",
    "它建议我今晚记下结束复习和喝咖啡的时间，明早补上睡觉和起床的时间。",
    "点一下，就把计划和三天后的回访一起存好了。完成后，直接在对话里打卡。",
    "我们把演示时间快进三天。重新打开页面，助手主动来问，记的时候有什么不方便？",
    "我说，晚自习结束太晚，回去就忘了记。",
    "这次模型的草稿没通过核验，助手改用本机建议，把任务减到一件事。",
    "早上醒来，只记自己有没有睡够。确认后，原来的计划就更新了。",
    "再看一张模拟化验单。图片在本机识别，核对数值和单位后，带入对话。",
    "这次的谷丙转氨酶比上次高了七个单位。这里只比较数值，不据此判断病情。",
    "过敏史、正在吃的药和既往病史，会先列出来，等我核对后再保存。",
    "接着我只问，头疼能吃布洛芬吗？助手查到我正在服用华法林，提示合用可能增加出血风险。",
    "这里可以追溯到药品标签。索引覆盖有限，具体用药还得请医生或药师核对。",
    "最后，生成一份就诊小结。用药、过敏史、睡眠记录，还有上次回访的变化，都整理在一起了。",
    "带着这些记录去就诊，就能把最近发生的变化说得更清楚。",
]


def wav(i):
    return WORK / ("voice%02d-" % i + hashlib.sha256(LINES[i].encode()).hexdigest()[:8] + ".wav")


def synth(c, i):
    if wav(i).exists():
        return
    payload = dict(
        model="qwen-audio-3.1-tts-flash",
        input=dict(
            text=LINES[i],
            voice="longanlingxi_v3.1",
            rate=1,
            pitch=1,
            format="pcm",
            sample_rate=SR,
            seed=360,
            language_hints=["zh"],
            instruction="在电脑前，给身旁的朋友演示一款私人健康助手。语气亲切自然，有一点好奇，说话清晰流畅，节奏轻快，句子衔接紧密，不要播音腔。",
        ),
    )
    pcm = bytearray()
    done = False
    with requests.post(
        c["endpoints"]["speech"],
        headers={"Authorization": "Bearer " + c["api_key"], "X-DashScope-SSE": "enable"},
        json=payload,
        stream=True,
        timeout=(12, 70),
    ) as r:
        if not r.ok:
            raise ValueError(r.status_code, r.json().get("code"))
        for ln in r.iter_lines():
            if not ln.startswith(b"data:"):
                continue
            event = json.loads(ln[5:])
            if event.get("code"):
                raise ValueError(event["code"])
            o = event.get("output") or {}
            pcm.extend(base64.b64decode((o.get("audio") or {}).get("data", "")))
            done |= o.get("finish_reason") == "stop"
    if not done or len(pcm) < SR:
        raise ValueError("音频不完整")
    with wave.open(str(wav(i)), "wb") as f:
        f.setparams((1, 2, SR, 0, "NONE", "NONE"))
        f.writeframes(pcm)
    print(i, round(len(pcm) / 2 / SR, 2), flush=True)


if __name__ == "__main__":
    folder = Path.home() / ".config/codex-credentials"
    assert (
        "aliyun" in json.loads((folder / "registry.json").read_text(encoding="utf-8-sig"))["providers"]
    )
    spec = importlib.util.spec_from_file_location("credentials", folder / "client.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cfg = mod.load_credentials("aliyun")
    WORK.mkdir(parents=True, exist_ok=True)
    for i in range(len(LINES)):
        try:
            synth(cfg, i)
        except requests.RequestException as exc:
            raise SystemExit(type(exc).__name__) from None
