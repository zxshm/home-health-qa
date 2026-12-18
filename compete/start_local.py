"""在本机显式选用凭据索引中的百炼服务。普通启动仍由 app.py 处理。"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
from urllib.parse import urlsplit


def local_provider():
    folder = Path.home() / ".config" / "codex-credentials"
    registry = json.loads((folder / "registry.json").read_text(encoding="utf-8-sig"))
    if "aliyun" not in registry["providers"]:
        raise ValueError
    spec = importlib.util.spec_from_file_location("local_credentials", folder / "client.py")
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    provider = client.load_credentials("aliyun")
    url = provider["endpoints"]["openai"]
    if not provider["api_key"] or urlsplit(url).scheme != "https":
        raise ValueError
    return url.rstrip("/"), provider["api_key"]


def main():
    parser = argparse.ArgumentParser(description="在本机启动私人健康咨询")
    parser.add_argument("--aliyun", action="store_true", required=True,
                        help="使用本机已登记的百炼服务，提问与授权资料可能发送至云端并产生费用")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--ocr", action="store_true", help="启用本机 RapidOCR 图片文字识别")
    args = parser.parse_args()
    try:
        url, key = local_provider()
    except Exception:
        raise SystemExit("无法读取本机百炼服务，请检查凭据索引、客户端与 HTTPS 端点。") from None
    os.environ.update(ENABLE_RAG="public", ENABLE_OCR="1" if args.ocr else "0", OCR_ENGINE="rapidocr",
                      LLM_MODEL="qwen4-max",
                      LLM_BASE_URL=url, LLM_API_KEY="")
    import app
    app.API_KEY = key
    app.app.config["DESKTOP_REMINDERS"] = True
    app.app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]
    print(f"打开 http://127.0.0.1:{args.port}/personal ，仅用虚构资料试用。百炼调用可能计费。")
    import clock_reminders
    clock_reminders.start(app.app)
    app.app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
