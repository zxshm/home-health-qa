"""按实录剪辑点配音，竖线用于字幕换句，不送到语音服务。"""

import importlib.util
import json
from pathlib import Path
import showcase_voice as voice

WORK = voice.ROOT / "build" / "dialog"
SCRIPT = [
    "空腹血糖正常，|为什么糖化血红蛋白却偏高了？",
    "这是知安，一个能查资料、读报告，|也能跟进个人计划的健康助手。",
    "我把这张模拟检验单放进对话框，|什么都不写，直接发送。",
    "看这里。它先在本机读出指标，|再查医学知识库，调出上次的记录，核对单位。",
    "上次是百分之五点八，|这次是百分之六点二，|升了零点四个百分点。",
    "空腹血糖只反映采血那一刻。|糖化血红蛋白反映的是近三个月的平均水平。",
    "我已经开启自动归档。|原件在本机加密保存，这次新增的记录也能撤销。",
    "我接着问，如果有缺铁性贫血，|这个结果还可靠吗？",
    "这一次，知安查完本地资料，又联网检索论文。|它找到了六篇候选，选读了其中一篇系统综述。",
    "点开这句回答，就能对照英文原文。|不同研究的结果并不完全一致，|不能只凭一个指标下结论。",
    "再换个问题。|我想改善睡眠，能不能根据我的记录，做个计划？",
    "这次提问没说我上夜班。|知安从授权的作息笔记里，|找到了下班时间和卧室临街这两个线索。",
    "它又调出十四天的睡眠记录。|前一周平均七小时，最近一周只有六小时。",
    "结合轮班人群的睡眠建议，|它把计划放在早晨八点入睡前，|先从减少噪音和遮光做起。",
    "我点一下确认。|一周后，它会再问我，白天睡得怎么样，|执行起来有没有困难。",
    "从一张报告，到一个能跟进的计划。|这就是知安。",
]
voice.WORK = WORK
voice.LINES = [s.replace("|", "") for s in SCRIPT]
wav = voice.wav
if __name__ == "__main__":
    folder = Path.home() / ".config/codex-credentials"
    assert "aliyun" in json.loads((folder / "registry.json").read_text(encoding="utf-8-sig"))["providers"]
    spec = importlib.util.spec_from_file_location("credentials", folder / "client.py")
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    cfg = client.load_credentials("aliyun")
    WORK.mkdir(exist_ok=True, parents=True)
    for i in range(len(SCRIPT)):
        try:
            voice.synth(cfg, i)
        except voice.requests.RequestException as error:
            raise SystemExit(type(error).__name__) from None
