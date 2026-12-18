"""仅在本机网页管理当前会话的兼容模型。凭据不进入数据库、浏览器存储或响应。"""

from dataclasses import dataclass, field
from ipaddress import ip_address
import json
import re
import socket
import time
from urllib.parse import urlsplit

from flask import g, jsonify, request
import requests

import profiles
from profiles import Client, _error, _body


@dataclass(frozen=True)
class Model:
    url: str
    name: str
    key: str = field(repr=False)


def custom(body):
    url, name, key = (body.get(k, "") for k in ("url", "name", "key"))
    if not all(isinstance(x, str) for x in (url, name, key)):
        raise ValueError
    url = url.strip().rstrip("/").removesuffix("/chat/completions").rstrip("/")
    name, key = name.strip(), key.strip()
    if not re.fullmatch(r"[\w./:@+-]{1,150}", name) or not re.fullmatch(r"[!-~]{0,4096}", key):
        raise ValueError
    if not re.fullmatch(r"https?://[a-zA-Z0-9.\[\]:-]+(?:/[\w.~/-]*)?", url) or len(url) > 512:
        raise ValueError
    parts = urlsplit(url)
    if not parts.hostname or parts.port == 0 or ".." in parts.path:
        raise ValueError
    if parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        if parts.scheme != "https":
            raise ValueError
        addresses = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
        if not addresses or any(not ip_address(a[4][0]).is_global for a in addresses):
            raise ValueError
    return Model(url, name, key)


def probe(model):
    # 使用无个人资料的工具请求，拒绝仅返回普通文本或跳转的端点。
    tool = {
        "type": "function",
        "function": {
            "name": "check_connection",
            "description": "检查连接",
            "parameters": {"type": "object", "properties": {}},
        },
    }
    payload = dict(
        model=model.name,
        messages=[dict(role="user", content="请调用 check_connection，不要回答文字。")],
        tools=[tool],
        tool_choice="required",
        max_tokens=256,
        stream=False,
        temperature=0.2,
    )
    if model.name.lower().startswith("qwen"):
        payload["enable_thinking"] = False
    headers = {"Authorization": "Bearer " + model.key} if model.key else {}
    # 自定义目标不使用机器的默认 .netrc 身份。
    with requests.Session() as http:
        http.trust_env = False
        with http.post(
            model.url + "/chat/completions",
            headers=headers,
            json=payload,
            stream=True,
            timeout=(5, 20),
            allow_redirects=False,
        ) as response:
            if response.status_code != 200:
                message = {
                    401: "认证失败，请检查 API Key",
                    403: "服务拒绝访问，请核对密钥权限",
                    404: "未找到接口或模型，请核对地址和模型 ID",
                    429: "请求受限，请检查配额或稍后重试",
                    400: "请检查模型 ID 及强制工具调用支持",
                    422: "服务不支持当前工具参数",
                }.get(response.status_code, "服务未正常响应，请检查地址和网络")
                return f"{message}（HTTP {response.status_code}）"
            raw = bytearray()
            for chunk in response.iter_content(16384):
                raw.extend(chunk)
                if len(raw) > 262144:
                    return "测试响应过大，请检查接口"
            try:
                call = json.loads(raw)["choices"][0]["message"]["tool_calls"][0]
                if (
                    call["function"]["name"] == "check_connection"
                    and call.get("type") == "function"
                    and isinstance(call.get("id"), str)
                    and 0 < len(call["id"]) <= 128
                    and json.loads(call["function"]["arguments"]) == {}
                ):
                    return ""
            except (ValueError, IndexError, TypeError, KeyError):
                pass
            return "未收到有效的工具调用，请选择支持 tool_calls 的对话模型"


def manage(default):
    if (
        g.mobile
        or request.remote_addr not in ("127.0.0.1", "::1")
        or urlsplit(request.host_url).hostname not in ("localhost", "127.0.0.1", "::1")
        or request.headers.get("X-Health-View") != g.client.view
    ):
        return _error("请在运行此服务的电脑上打开本机网页配置模型", 403)
    current = g.client.connection
    if request.method == "GET":
        return jsonify(
            success=True,
            custom=bool(current),
            name=(current or default).name,
            url=current.url if current else "",
            configured=bool((current or default).url),
            default=default.name if default.url else "未配置",
        )
    body = _body()
    action = body.get("action")
    if action not in ("test", "apply", "reset", "test_default"):
        return _error("请选择连接操作")
    if action in ("apply", "reset") and body.get("confirmed") is not True:
        return _error("请先确认切换服务")
    client = g.client
    if not client.turning.acquire(blocking=False):
        return _error("请等待当前任务结束", 409)
    try:
        candidate = None
        elapsed = None
        if action != "reset":
            start = time.monotonic()
            try:
                candidate = default if action == "test_default" else custom(body)
                if not candidate.url or not candidate.name:
                    return _error("当前未配置默认模型")
                error = probe(candidate)
            except requests.Timeout:
                return _error("连接超时，请检查网络及服务状态", 504)
            except (requests.RequestException, OSError):
                return _error("无法连接，请检查域名、端口和证书", 502)
            except (ValueError, UnicodeError):
                return _error("请使用公网 HTTPS 地址或本机回环地址，检查模型 ID 和密钥格式")
            if error:
                return _error(error, 502)
            elapsed = round((time.monotonic() - start) * 1000)
        if action in ("reset", "apply"):
            with profiles._lock:
                if profiles._clients.get(g.token) is not client:
                    return _error("当前会话已变化，请重新打开页面", 409)
                # 保留已解锁身份和独立用药计划，丢弃旧模型的历史和待确认操作。
                profiles._rotate(Client(client.account, client.key, plans=client.plans, connection=candidate))
        return jsonify(success=True, elapsed=elapsed)
    finally:
        client.turning.release()
