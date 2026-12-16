"""解析兼容 Chat Completions 的流，隔离工具参数、思考标签和未结束的引用。"""
import json
import re
import time

from evidence import verify_citations


def visible_prefix(text, final=False):
    text = re.sub(r"<think\b[^>]*>.*?(?:</think\s*>|$)", "", text, flags=re.I | re.S)
    if not final:
        # 工具调用和引用可能分散在多个 SSE 数据块中。
        text = re.sub(r"(?:<[^>]*|[\[【][\s\d,，、–\-]*)$", "", text)
    return text


def consume(response, references, *, publish=True, deadline=None):
    raw, published, calls = "", "", {}
    finished = False
    try:
        response.raise_for_status()
        for line in response.iter_lines(chunk_size=1):
            if deadline and time.monotonic() >= deadline:
                raise TimeoutError
            if not line.startswith(b"data:"):
                continue
            frame = line[5:].strip()
            if frame == b"[DONE]":
                finished = True
                break
            payload = json.loads(frame)
            if payload.get("error"):
                raise RuntimeError("模型流返回错误")
            choices = payload.get("choices", [])
            if not choices:
                continue
            if finished:
                raise RuntimeError("结束事件后还有回复")
            choice = choices[0]
            delta = choice.get("delta", {})
            reason = choice.get("finish_reason")
            if reason and reason not in ("stop", "tool_calls"):
                raise RuntimeError("模型未完成回复")
            finished = finished or bool(reason)
            for part in delta.get("tool_calls") or []:
                index = part["index"]
                if type(index) is not int or not 0 <= index < 6:
                    raise ValueError("工具编号越界")
                call = calls.setdefault(index, {"id": "", "type": "function",
                                                "function": {"name": "", "arguments": ""}})
                if part.get("id"):
                    if call["id"] and call["id"] != part["id"]:
                        raise ValueError("工具调用标识冲突")
                    call["id"] = part["id"]
                if part.get("type"):
                    call["type"] = part["type"]
                for field in ("name", "arguments"):
                    call["function"][field] += (part.get("function") or {}).get(field) or ""
                    if len(call["function"][field]) > 2048:
                        raise ValueError("工具参数过长")
            content = delta.get("content") or ""
            if not content:
                continue
            raw += content
            if len(raw) > 32000:
                raise ValueError("回复过长")
            if publish and not calls:
                visible = visible_prefix(raw)
                if re.search(r"<tool_call\b|<function=", visible, re.I):
                    raise ValueError("模型输出了工具协议")
                _, status = verify_citations(visible, references)
                if status != "invalid" and len(visible) > len(published) and visible.startswith(published):
                    yield {"content": visible[len(published):]}
                    published = visible
        if not finished:
            raise RuntimeError("模型流意外中断")
        return {"content": visible_prefix(raw, final=True), "tool_calls": [calls[i] for i in sorted(calls)],
                "published": published}
    finally:
        response.close()
