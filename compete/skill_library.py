"""从本地只读目录发现技能说明。文档只提供知识，不能注册可执行代码或扩大权限。"""

from pathlib import Path
import re


def discover(root=None):
    root = root or Path(__file__).with_name("skills")
    result = {}
    for path in sorted(root.glob("*/SKILL.md")):
        name = path.parent.name
        if not re.fullmatch("[a-z0-9-]{2,48}", name) or not path.resolve().is_relative_to(root.resolve()):
            continue
        if path.stat().st_size > 20000:
            continue
        title, _, body = path.read_text("utf-8").partition("\n")
        if title.startswith("# ") and body.strip():
            result[name] = dict(title=title[2:].strip()[:80], content=body.strip()[:4800])
    return result
