"""用 Node 模拟微信小程序事件。只连接临时的本机 Flask 服务。"""
import logging
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from werkzeug.serving import make_server


ROOT = Path(__file__).resolve().parents[1]


def main():
    os.environ.update(ENABLE_RAG="public", ENABLE_OCR="0", LLM_BASE_URL="", LLM_MODEL="test", LLM_API_KEY="")
    sys.path.insert(0, str(ROOT / "compete"))
    import app

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory() as tmp:
        app.app.config["HEALTH_DB"] = str(Path(tmp) / "records.sqlite3")
        server = make_server("127.0.0.1", 0, app.app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run(["node", str(ROOT / "tests" / "mini_client.js"),
                            f"http://127.0.0.1:{server.server_port}"], cwd=ROOT, check=True, timeout=40)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    main()
