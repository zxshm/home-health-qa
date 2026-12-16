# 居家健康智能体与知识库问答

用浏览器或微信小程序体验健康科普问答、预问诊、检查报告解读、医院科室咨询和用药信息查询。小程序还提供健康记录和用药计划。后端使用 Flask，可接入兼容 OpenAI Chat Completions 的模型，内置本地科普资料检索，可选语义检索和图片文字识别。

> 本项目供学习和原型演示使用。模型回答和文字识别都可能出错，不能作为诊断、处方或调整用药的依据。请用虚构数据测试，紧急情况请及时就医。

## 快速启动

建议使用 Python 3.11。以下命令在仓库根目录的 PowerShell 中运行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r compete/requirements.txt
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

打开 [Web 页面](http://127.0.0.1:5000/) 或查看 [服务状态](http://127.0.0.1:5000/api/health)。此时可直接使用「只查知识库」。要生成回答，还需要可用的模型服务。按 Ctrl+C 停止后端，按下例设置环境变量并重新启动。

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

## 健康智能体

在网页或小程序首页选择 **健康智能体**。可以先试试下面三种任务。

| 输入示例 | 可以检查什么 |
| --- | --- |
| 身高 180 cm，上次体重 85 kg，现在 81 kg。请计算 BMI 和体重变化。 | 工具记录应显示 BMI 25.0 和体重变化 −4 kg。 |
| 请查本地知识库，HbA1c 反映多长时间的血糖？ | 查看检索到的资料，打开原文核对时间范围。 |
| 请准备 2032-02-03 08:30 的健康记录提醒。 | 查看草稿，确认后导出或添加到日历。请使用未来的当地时间。 |

[智能体](compete/health_agent.py) 使用 Chat Completions 的 `tools` 和 `tool_calls` 协议。模型可直接回答、询问缺少的信息，或调用 BMI 计算、指标对比、知识库检索、提醒草稿四个工具。服务端验证参数并把执行结果交还模型，每次提问最多执行 3 轮、6 次工具调用。记录中展示工具名称和结果摘要。

- 智能体模式需要服务和模型支持函数调用。请将 `LLM_MODEL` 设为服务已开通的兼容模型，例如 `qwen-flash`。原有普通问答可独立使用。
- 指标比较要求同一项目和相同单位，数字来自用户描述，使用前请核对。模型不会自动读取手机健康档案。报告图片请先使用原有 OCR 功能，核对后自行提供已脱敏的文本。
- 草稿要求在本条消息中明确写出 `YYYY-MM-DD HH:MM`。网页确认后下载 `.ics`，需手动导入日历。小程序确认后请求系统日历权限。日历仅使用固定标题「健康记录」，请勿将其用作唯一的服药提醒。
- 接口使用 `POST /api/chat`，请求体示例为 `{"mode":"agent","message":"我身高180厘米，体重81千克，请计算BMI。"}`。返回的 `steps`、`references`、`draft` 分别表示执行摘要、检索资料和草稿。流式接口 `/api/chat/stream` 依次推送工具事件、完整回答和结束事件。会话历史不保存原始工具调用报文。

## 数据流

```mermaid
flowchart LR
    W[Web 页面] --> F[Flask 后端]
    M[微信小程序] --> F
    M -->|报告图片| O[服务端 PaddleOCR]
    O -->|识别文本| M
    F -->|可选检索| R[本地 BM25 与可选 FAISS 索引]
    R -->|参考问答| F
    F -->|问题、上下文与可选参考资料| L[配置的语言模型]
    L -->|回答或工具请求| F
    F -->|校验后执行| T[计算与提醒草稿]
    T -->|工具结果| F
```

- [后端与 API](compete/app.py) 提供普通问答 `POST /api/chat` 和流式问答 `POST /api/chat/stream`。继续同一轮对话时传回上次返回的 `session_id`。
- [Web 页面](compete/templates/index.html) 由 Flask 同源提供。Markdown 渲染依赖 jsDelivr 上的 marked 和 DOMPurify，加载失败时回退为纯文本。
- [小程序](miniprogram/) 可在微信开发者工具中导入。默认使用测试标识 `touristappid`，[接口地址](miniprogram/app.js) 指向电脑本机。真机上的 `127.0.0.1` 指向手机自身。真机调试请配置自己的 AppID、受保护的 HTTPS 后端及微信合法域名，并开启域名校验。

## 知识库和混合检索

默认使用标准 Python 自带的 SQLite（需启用 FTS5）运行 [26 条中文科普问答](compete/knowledge/public_qa.json)。这些简短问答根据世界卫生组织、美国 CDC、MedlinePlus 和美国 NIGMS 公开资料整理，每条都附原文地址。它们覆盖常见检验缩写、血压、饮食、运动和睡眠等主题，范围有限，未经临床验证。

网页和小程序的健康智能体、医学问答页面提供 **只查知识库**。此操作只调用自己的后端，既不生成回答也不向大模型发送查询。小程序可点击来源复制原文链接。检索资料仅表示本轮找到的候选依据，请核对原文和回答是否相符。

```powershell
$body = @{query = "HbA1c"; top_k = 3} | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:5000/api/rag/search' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

| `ENABLE_RAG` | 启动时读取的资料 |
| --- | --- |
| 未设置或 `public` | 仅内置公开资料，在内存中构建关键词索引 |
| `1` | 优先加载自建索引，无索引时使用内置资料 |
| `0` | 禁用知识库，智能体不提供检索工具 |

单次问答也可传入 `"use_rag": false`。访问 [检索状态](http://127.0.0.1:5000/api/rag/status) 查看 `document_count`、`index_type` 和 `vector_status`。

### 添加自己的问答

只使用获得授权且已脱敏的资料。在仓库根目录新建 `data/knowledge.json`，使用 UTF-8 编码。构建时还会自动合并存在的 `huatuo_data/huatuo_clean.json` 和 `huatuo26m_data/huatuo26m_lite.json`。请先确认这些目录中没有不应使用的内容。

```json
[
  {"question":"什么是睡眠日记？","answer":"记录每天的就寝时间、起床时间和睡眠感受的表格。","keywords":"睡眠记录 作息日记","source":"示例笔记"}
]
```

`keywords` 和 `source` 可省略。自建资料请避免在来源中写入姓名或内部路径。仅内置资料使用可点击的原文链接。

在停止后端后选择一种构建方式。仅使用关键词时无需下载模型。

```powershell
.\.venv\Scripts\python.exe -X utf8 compete/build_vector_index.py --keyword-only
```

需要语义检索时，安装可选依赖并运行完整构建。首次构建可能下载 `paraphrase-multilingual-MiniLM-L12-v2`，大规模语料需要额外内存和磁盘空间。

```powershell
.\.venv\Scripts\python.exe -m pip install -r compete/requirements-rag.txt
.\.venv\Scripts\python.exe -X utf8 compete/build_vector_index.py
```

构建后在同一终端启动后端。

```powershell
$env:ENABLE_RAG = "1"
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

[关键词检索](compete/rag_store.py) 对中文按相邻双字切分，保留英文缩写并归一化全角字符。BM25 对标题和别名赋予更高权重。[混合检索](compete/rag_service.py) 使用 FAISS 召回语义候选，并以倒数排名融合两路结果，按问题去重。`score` 是融合排序分，`cosine` 是可选的向量余弦相似度，两者都不能当成医学可信度。向量初筛阈值 `RAG_MIN_COSINE` 默认 0.45，需按具体语料评估。无匹配时允许返回空列表。

新索引存放在 `compete/rag_index/`。SQLite 文件包含问答原文，语义索引还会生成 `vectors.bin`。仅加载自行构建的可信索引。向量依赖、缓存或文件校验失败时保留关键词检索。启用本机模式且不存在新索引时，可读取原版 `documents.pkl` 和 `faiss_index_ivf.bin` 进行向量检索，关键词部分仍只覆盖内置资料。要让两种检索都覆盖自建问答，请重新构建。

## 可选功能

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

## 离线测试

在仓库根目录运行 `python -m unittest discover -s tests -v`。测试使用虚构数据和模拟模型，不调用外部服务。缺少 FAISS 时会跳过向量测试。

## 许可

项目代码采用 [MIT 许可证](LICENSE)。第三方依赖、模型和自行准备的数据分别遵循各自的许可条件。
