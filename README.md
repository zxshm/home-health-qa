# 居家健康科普与智能问答

用浏览器或微信小程序体验健康科普问答、预问诊、检查报告解读、医院科室咨询和用药信息查询。小程序还提供健康记录和用药计划。后端使用 Flask，可接入兼容 OpenAI Chat Completions 的模型，也可按需启用本地知识库检索和图片文字识别。

> 本项目供学习和原型演示使用。模型回答和文字识别都可能出错，不能作为诊断、处方或调整用药的依据。请用虚构数据测试，紧急情况请及时就医。

## 快速启动

建议使用 Python 3.11。以下命令在仓库根目录的 PowerShell 中运行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r compete/requirements.txt
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

打开 [Web 页面](http://127.0.0.1:5000/) 或查看 [服务状态](http://127.0.0.1:5000/api/health)。这里只启动页面和后端。要生成回答，还需要可用的模型服务。按 Ctrl+C 停止后端，按下例设置环境变量并重新启动。

```powershell
# 示例假设本机已有兼容服务，请把地址和模型名换成该服务实际提供的值。
$env:LLM_BASE_URL = "http://127.0.0.1:8000/v1"
$env:LLM_MODEL = "local-model"
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

后端会在地址末尾追加 `/chat/completions`。需要认证时，请通过服务端的安全配置注入 `LLM_API_KEY`。不要把密钥写进前端、代码或提交记录。远程模型请使用 HTTPS。`model_configured` 只表示已设置地址和模型名，实际连通性请通过问答验证。

在另一个终端发送一条示例问题，也可以直接在网页上提问。

```powershell
$body = @{ message = '什么是睡眠节律？'; mode = 'qa' } | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:5000/api/chat' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

## 数据流

```mermaid
flowchart LR
    W[Web 页面] --> F[Flask 后端]
    M[微信小程序] --> F
    M -->|报告图片| O[服务端 PaddleOCR]
    O -->|识别文本| M
    F -->|可选检索| R[本地 FAISS 索引]
    R -->|参考问答| F
    F -->|问题、上下文与可选参考资料| L[配置的语言模型]
    L -->|普通或流式回答| F
```

- [后端与 API](compete/app.py) 提供普通问答 `POST /api/chat` 和流式问答 `POST /api/chat/stream`。继续同一轮对话时传回上次返回的 `session_id`。
- [Web 页面](compete/templates/index.html) 由 Flask 同源提供。Markdown 渲染依赖 jsDelivr 上的 marked 和 DOMPurify，加载失败时回退为纯文本。
- [小程序](miniprogram/) 可在微信开发者工具中导入。默认使用测试标识 `touristappid`，[接口地址](miniprogram/app.js) 指向电脑本机。真机上的 `127.0.0.1` 指向手机自身。真机调试请配置自己的 AppID、受保护的 HTTPS 后端及微信合法域名，并开启域名校验。

## 可选功能

### 用自己的问答资料启用检索

仓库不包含医疗数据、模型权重或预构建索引。请使用获得授权且已脱敏的问答，在根目录创建 `huatuo_data/huatuo_clean.json` 或 `huatuo26m_data/huatuo26m_lite.json`。两份文件同时存在时将合并加载。文件使用 UTF-8 编码，内容为 JSON 数组。

```json
[
  {"question": "什么是睡眠日记？", "answer": "记录每天的就寝时间、起床时间和睡眠感受的表格。"}
]
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r compete/requirements-rag.txt
.\.venv\Scripts\python.exe -X utf8 compete/build_vector_index.py
$env:ENABLE_RAG = "1"
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

[构建脚本](compete/build_vector_index.py) 首次运行可能需要联网下载 `paraphrase-multilingual-MiniLM-L12-v2`。少于 4096 条资料时使用精确检索，较大语料使用 IVF 索引。索引保存在 `compete/rag_index/`，其中包含原始问答和 pickle 文件，**只加载自己构建的可信索引**。更新资料后请重新构建。

打开 [检索状态](http://127.0.0.1:5000/api/rag/status)，确认 `is_ready` 为 `true`。单次问答可传入 `"use_rag": false` 跳过检索。参考资料的相关性和正确性仍需人工判断。

### 识别报告图片

```powershell
.\.venv\Scripts\python.exe -m pip install -r compete/requirements-ocr.txt
$env:ENABLE_OCR = "1"
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

本地 OCR 使用 PaddleOCR 2.x 的 CPU 接口，首次运行可能下载模型。请检查服务状态中的 `ocr_status.is_ready`。向 `POST /api/ocr` 提交表单文件字段 `image` 即可识别。请先核对数值和单位，再决定是否提交文本供模型解读。

## 隐私与部署边界

- 默认监听 `127.0.0.1:5000`，调试模式关闭。当前演示版没有用户认证和按用户隔离的访问控制。不要直接暴露到公网或多人共用网络。
- 后端会话和用药计划接口使用进程内存，重启会清空。小程序会将部分健康记录、报告和用药计划保存在设备本地，重启后端不会清除这些记录。
- 模型服务可收到问题、对话历史、表单内容、提交的识别文本和检索片段。接入第三方服务前请先评估其数据处理政策。需要离线处理时，请使用本地模型，提前准备权重，并把页面依赖改为本地资源。
- 发布前请检查暂存区和提交历史，排除真实病历、截图、密钥、AppID、私人服务地址及本地配置。

## 许可

项目代码采用 [MIT 许可证](LICENSE)。第三方依赖、模型和自行准备的数据分别遵循各自的许可条件。
