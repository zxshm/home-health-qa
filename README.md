# 私人健康咨询与居家健康智能体

## [▶ 观看实操演示 · 私人健康助手如何用好档案？](https://zxshm.github.io/home-health-qa/)

**1 分 55 秒 · 中文字幕 · 无配音**　[在线播放与章节跳转](https://zxshm.github.io/home-health-qa/) ｜ [1080p 高清 MP4](https://zxshm.github.io/home-health-qa/demo.mp4?v=3)

“最近上课总犯困，结合我的睡眠记录和生活习惯，能从哪里开始改善？”

用户只授权两类资料。智能体查阅保存的咖啡习惯和六次睡眠记录，再检索本地科普。回答中的个人线索、工具记录和原文出处都可以展开核对。用户确认计划、打卡、填写反馈后，可以带着这些变化继续咨询。

[![观看私人健康助手实操，查看授权查档、计算与知识库检索过程](https://raw.githubusercontent.com/zxshm/home-health-qa/gh-pages/poster.webp?v=3)](https://zxshm.github.io/home-health-qa/)

| 时间 | 实操内容 |
| --- | --- |
| 00:03 | 确认健康记忆，核对报告识别结果，导入设备记录 |
| 00:17 | 授权私人咨询，展开模型查询过程、科普原文和就诊小结 |
| 00:43 | 制订睡眠计划、打卡、完成随访，再比较前后两周 |
| **01:10** | **独立演示页分步展示查档、计算、检索，以及不授权时的区别** |
| 01:40 | 药盒文字识别、既往反应核对与急症提示 |

演示使用虚构档案和真实界面，操作与等待时间经剪辑，随访为演示提前触发。私人咨询可一次批量查询多类资料，独立演示页则逐步展示工具调用。仅供科普，不能替代医生诊疗。

视频中的私人咨询和随访展示本地开发版本。当前公开源码可复现下方的多步工具调用示例。

<details>
<summary>复现 01:10 的多步工具调用</summary>

按下文说明安装依赖，配置兼容工具调用的模型服务。停止普通后端，运行 `python -X utf8 compete/agent_demo.py` 并打开[工具演示页](http://127.0.0.1:5000/agent-demo)。点击「载入示例档案」，输入「我最近两次糖化血红蛋白变化了多少？这项指标反映的是哪段时间的血糖？」，选择糖化血红蛋白，勾选本次授权并开始任务。

- [独立演示入口](compete/agent_demo.py) 使用临时加密档案和内置科普库，正常退出时清理临时数据库。仅用虚构数据，不接入日常档案。普通 `app.py` 启动时没有新增读档权限。
- 模型从当前允许的工具中发起调用。后端按日期筛选最近两次记录，复用项目的指标校验和差值计算，再将计算结果和模型选中的科普原文组合展示。引用可以点开核对。模型的选择可能因服务和版本不同而变化。
- 授权只对本次选定的指标生效。若查询了档案，模型可收到该指标的编码、数值与单位，检测日期只在本地显示。不授权时仅提供知识库检索工具。输入的问题和检索片段也会发送给配置的模型，调用可能计费。

</details>

一个用 Flask、浏览器和微信小程序实现的中文健康科普原型。可以离线查资料、整理检查记录，也可以接入支持工具调用的语言模型，完成计算、检索和提醒草稿等多步任务。

> 仅供学习和原型演示。请使用虚构数据。模型回答、检索结果和图片识别均可能出错，不能用于诊断、开处方或调整用药。遇到紧急情况，请直接联系当地急救服务。

## 快速体验

建议使用 Python 3.11 或 3.12，SQLite 需要支持 FTS5。以下命令在仓库根目录的 PowerShell 中执行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r compete/requirements.txt
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

打开 [健康助手](http://127.0.0.1:5000/) 或 [服务状态](http://127.0.0.1:5000/api/health)。默认只监听本机，尚未配置大模型时，可以先试以下两个流程。

1. 在「健康智能体」或「医学问答」中输入 `HbA1c`，点击「只查知识库」，查看科普片段及原文出处。点击外部来源会访问对应网站。
2. 打开 [健康档案与趋势](http://127.0.0.1:5000/records)，新建测试档案。选一个过去的日期，粘贴下方示例，点击「提取并核对」。核对每项内容后确认保存，再换一个更晚的日期录入 `ALT 28 U/L`。勾选两次 ALT 记录，可以查看变化量 −7 U/L 并预填对比问题。

```text
ALT 35 U/L 7-40
GLU 5.6 mmol/L 3.9-6.1
TSH 2.4 mIU/L
```

示例数字仅用于演示界面，参考范围应以具体报告为准。预填后还可编辑，点击「开始任务」才会提交给配置的模型。

## 接入模型与健康智能体

按 Ctrl+C 停止后端。在同一个终端设置兼容 OpenAI Chat Completions 的服务地址和实际模型名，再启动服务。

```powershell
# 示例假设本机已运行兼容的模型服务
$env:LLM_BASE_URL = "http://127.0.0.1:8000/v1"
$env:LLM_MODEL = "local-model"
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

后端会在基地址末尾追加 `/chat/completions`。需要认证时，将 `LLM_API_KEY` 通过服务端的安全配置注入进程，远程服务应使用 HTTPS。请勿在前端或仓库中填写密钥。`model_configured` 只表示已设置地址和模型名。智能体要求模型支持 `tools` 和 `tool_calls`，例如已开通的 `qwen-flash`。普通问答可单独使用。

| 试着发送 | 如何核对 |
| --- | --- |
| 身高 180 cm，上次体重 85 kg，现在 81 kg。请计算 BMI 和体重变化。 | 工具摘要应为 BMI 25.0、体重变化 −4 kg。 |
| 上次 ALT 35 U/L，本次 AST 28 U/L。请对比。 | 两种指标不同，应要求核实，不能直接算差值。 |
| 请查本地知识库，HbA1c 反映多长时间的血糖？ | 对照资料编号，展开片段并打开原文核实。 |
| 请准备 2032-02-03 08:30 的健康记录提醒。 | 检查当地时间，在客户端确认后导出或添加日历。试用时请使用未来时间。 |

[智能体](compete/health_agent.py) 由模型决定调用哪些工具并读取结果，最多执行 3 轮、6 次工具调用，可再请求一次最终回答。后端为本轮设置 90 秒处理预算，网络等待和模型服务端实际运行时间仍受上游影响。

- **计算与对比** 会回查本条消息里的数值、项目、顺序和单位。表述有歧义时请同时写明上次和本次的数据。涉及百分数的绝对差值用百分点表示。工具无法验证用户实际身份、检测条件和报告真伪。
- **查资料** 会附上本轮检索候选。回答标注引用时会检查常见格式的编号是否存在。编号正确仍需核对原文，系统无法逐句证明医学结论。
- **提醒** 仅产生草稿，要求本条消息明确写出 `YYYY-MM-DD HH:MM`。网页确认后下载 `.ics`，需自行导入日历。小程序确认后请求系统日历权限。日历只使用固定标题「健康记录」，请勿作为唯一的服药提醒。
- **问答边界** 在默认检索开启时，医学问答和智能体对部分缺少依据的人群、诊疗或用药问题会提示资料不足。少数明确的紧急描述会触发急救提示。两者都使用有限的文字规则，可能漏判或误判。其他模式、禁用检索以及用户上传的自建语料需要额外审查。

## 健康档案与图片识别

[个人档案](compete/profiles.py) 与即时聊天分开。代号 2 至 64 个字符，独立口令 10 至 200 个字符。请使用随机代号、长且不复用的口令。代号会进行字符归一化并忽略大小写。口令不可找回。

- 目前有 [22 个指标](compete/medical_terms.py)，支持手工录入、粘贴文字、可选图片识别、编辑和删除。文字提取按行处理，缺少单位、存在多项或数值不明确时可能跳过。同一批最多保存 80 条，每个档案最多 2000 条。
- 图片或文字送到当前 Flask 后端提取草稿，程序不会把上传原图或整份报告存入档案。应事先裁掉姓名、条码等信息。逐项核对日期、项目、小数点、单位和参考范围后，再确认保存。图片识别置信度仅描述引擎的识别结果。
- 网页展示同项目、同单位最近 30 条记录的趋势，小程序展示最近 10 条。选取不同日期的两条记录后，后端按日期排序，仅用指标名称、数值、单位和先后顺序预填问题。日期、代号和参考范围不会自动进入该草稿。
- 记录保存在 `compete/data/records.sqlite3`，可通过 `HEALTH_DB` 指向受限目录。代号使用 SHA-256 摘要，口令与随机盐通过 scrypt 派生密钥，记录正文使用 AES-GCM 加密并校验完整性。数据库仍能看出代号摘要、记录标识、数量等元数据。服务端解锁后在内存中持有密钥并处理明文，管理员和设备安全仍需信任。

### 可选的 RapidOCR

```powershell
.\.venv\Scripts\python.exe -m pip install -r compete/requirements-rapidocr.txt
$env:ENABLE_OCR = "1"
$env:OCR_ENGINE = "rapidocr"
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

检查 `/api/health` 中的 `ocr_status.is_ready`。RapidOCR 在后端按文本框坐标整理行，返回每行最低识别置信度。请求体限制为 10 MB，RapidOCR 限制图像为 1600 万像素。旧版 PaddleOCR 2.x 方案可另建兼容环境安装 `compete/requirements-ocr.txt`，设置 `ENABLE_OCR=1`、`OCR_ENGINE=paddleocr`，首次运行可能下载模型。

## 知识库与混合检索

内置 [26 条中文科普问答](compete/knowledge/public_qa.json)，根据世界卫生组织、美国 CDC、MedlinePlus 和美国 NIGMS 共 23 个公开来源整理。内容覆盖部分检查指标、饮食、运动和睡眠等主题，未经临床验证。

| `ENABLE_RAG` | 后端启动时读取的资料 |
| --- | --- |
| 未设置或 `public` | 仅内置公开资料，使用内存关键词索引 |
| `1` | 优先加载本地已构建的索引，无索引时使用内置资料 |
| `0` | 关闭检索和智能体检索工具 |

[检索服务](compete/rag_service.py) 对缩写、别名、全角字符和部分口语表达做归一化。BM25 按中文双字和英文整词召回，可选 FAISS 向量召回。两路候选按倒数排名融合、去重，再按指标、意图和人群等限定词重排或过滤。`score` 表示融合阶段的排名分，`cosine` 是可选的向量相似度，都不能代表医学可信度。向量初筛阈值 `RAG_MIN_COSINE` 默认为 0.45。候选不足时允许返回空列表。

### 可选的轻量向量检索

停止后端后执行以下命令。构建会替换当前的本地索引，`--public-only` 只纳入内置资料。构建完成后，必须用 `ENABLE_RAG=1` 启动才能使用向量索引。

```powershell
.\.venv\Scripts\python.exe -m pip install -r compete/requirements-onnx.txt
.\.venv\Scripts\python.exe -X utf8 compete/build_vector_index.py --onnx --public-only
$env:ENABLE_RAG = "1"
.\.venv\Scripts\python.exe -X utf8 compete/app.py
```

首次构建从 Hugging Face 下载 [多语言 MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) 的分词器和量化模型。文件版本及 SHA-256 固定在 [加载器](compete/embedding.py) 中，默认缓存到 `~/.cache/home-health-qa/`，可用 `HEALTH_MODEL_CACHE` 修改。后端加载时不会主动下载向量模型。查看 [检索状态](http://127.0.0.1:5000/api/rag/status) 的 `index_type`、`vector_status` 和 `document_count`。向量文件校验失败或缺少相应依赖时，仍可使用已就绪的 SQLite 关键词库。

### 添加自己的问答

只使用已授权、已脱敏的内容。在仓库根目录新建 UTF-8 编码的 `data/knowledge.json`。

```json
[
  {"question":"什么是睡眠日记？","answer":"记录每天的就寝时间、起床时间和睡眠感受的表格。","keywords":"睡眠记录 作息日记","source":"示例笔记"}
]
```

`keywords` 和 `source` 可省略。停止服务后构建，以下命令三选一。**省略 `--public-only` 时还会合并现有的 `huatuo_data/huatuo_clean.json` 和 `huatuo26m_data/huatuo26m_lite.json`**，请先确认数据范围。

```powershell
# 只建关键词库，不下载模型
.\.venv\Scripts\python.exe -X utf8 compete/build_vector_index.py --keyword-only

# 使用上文安装的 ONNX 依赖
.\.venv\Scripts\python.exe -X utf8 compete/build_vector_index.py --onnx

# 使用原版 Sentence Transformers 依赖
.\.venv\Scripts\python.exe -m pip install -r compete/requirements-rag.txt
.\.venv\Scripts\python.exe -X utf8 compete/build_vector_index.py
```

用 `ENABLE_RAG=1` 重启。`compete/rag_index/` 内的 SQLite 索引含问答明文，向量版另有 `vectors.bin`。仅使用自己构建的可信索引。没有新版 SQLite 索引时，本地模式仍可尝试读取旧版 `documents.pkl` 和 `faiss_index_ivf.bin`，此时关键词只覆盖内置资料。新构建的自建问答不接受外部可点击链接。

## 接口与客户端

| 接口 | 用途 |
| --- | --- |
| `GET /api/health`、`GET /api/rag/status` | 查看模型配置、OCR、向量加载和文档数 |
| `POST /api/rag/search` | 仅检索，输入 `query` 和 1 至 10 的整数 `top_k` |
| `POST /api/chat` | 使用 `message`、`mode` 和可选 `session_id`，返回 JSON。`mode` 可选 `agent`、`qa`、`triage`、`report`、`medicine`、`imaging`、`hospital`、`health` |
| `POST /api/chat/stream` | 同样的输入，返回 SSE。事件包括 `step`、`content`、`done` 或 `error`。遇到 `replace: true` 时替换已有文字，以结束事件为准 |
| `GET /api/profile`、`POST /api/profile` | 查询解锁状态和指标字典，或执行 `create`、`unlock`、`lock` |
| `POST /api/ocr`、`POST /api/report/preview` | 分别接收表单文件 `image` 和 JSON 文本字段 `text`，只返回识别结果或待核对草稿 |
| `GET /api/records`、`POST /api/records`、`PUT /api/records/<id>`、`DELETE /api/records/<id>` | 读取、添加、编辑和删除。写操作要求已解锁并显式提交 `confirmed: true` |
| `POST /api/records/draft` | 接收两个记录编号 `ids`，只生成问题草稿 |

```powershell
$body = @{query = "HbA1c"; top_k = 3} | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:5000/api/rag/search' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

- 单次问答可传 `"use_rag": false`。`steps`、`references`、`draft` 和 `evidence` 表示工具摘要、参考资料、提醒草稿与依据状态。`numbered` 表示编号可对应，`candidates` 表示仅有候选，`insufficient` 表示依据不足，`invalid` 表示引用编号未通过，`urgent` 表示触发紧急提示，`none` 表示没有本轮引用。
- [网页](compete/templates/index.html) 使用本地脚本渲染基础 Markdown，支持流式回答与停止接收。部分回答需要等工具或编号检查后再显示。停止接收无法保证上游立即停止运行或停止计费。
- 在微信开发者工具中导入 [小程序](miniprogram/)。默认使用测试标识 `touristappid`，[接口地址](miniprogram/app.js) 指向电脑本机。真机上的 `127.0.0.1` 指向手机自身，调试请使用自己的 AppID、受保护的 HTTPS 后端及微信合法域名。小程序主对话目前使用普通 JSON 请求。

## 隐私与部署边界

- 默认仅限本机开发。公开演示没有全站登录、访问配额或完整的服务防护。不要直接暴露到公网或多人共用网络。配置远程后端时需要加密传输、身份验证和访问控制。应关闭调试模式，避免记录请求正文和凭据。
- 浏览器使用 HttpOnly、SameSite=Strict 会话 Cookie，HTTPS 下设置 Secure。小程序使用内存里的 `X-Health-Session` 和 `X-Health-Client: mini`。多轮会话需要同时保留客户端会话和 `session_id`。后端会话、聊天和用药计划接口使用单进程内存，闲置约一小时后失效，重启清空。新建、解锁或锁定档案会更换当前客户端会话。其他设备需分别锁定。
- [新档案](compete/templates/records.html) 仅保存主动确认的指标，重启后仍在。锁定不会删除记录。原小程序「健康管理」和「用药计划」使用的手机本地数据独立保存，不会自动迁移到新档案，锁定新档案也不会隐藏这些旧数据。
- 仅查知识库、识别图片、核对指标、生成对比草稿均不调用语言模型。提交问答或生成报告时，模型服务可能收到问题、表单、对话历史、提交的报告文字、参考片段及工具结果。原小程序「健康管理」生成报告会附带基本信息和最近至多五条本地健康记录。接入第三方前请评估数据处理政策。
- 仓库排除了数据库、模型、索引、上传目录和本地配置。请勿提交真实病历、个人信息、截图、AppID 或访问凭据。自建知识库与加密档案是两个独立存储，勿把个人数据当作公共检索资料。

## 验证与评测

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B -X utf8 tests/evaluate.py
# 已安装向量依赖并有缓存时，增加混合检索对照。首次获取模型可另加 --download
.\.venv\Scripts\python.exe -B -X utf8 tests/evaluate.py --onnx
# 已安装 Node.js 18 或更高版本时，可以模拟小程序页面事件
.\.venv\Scripts\python.exe -B -X utf8 tests/check_mini.py
```

[评测说明](docs/evaluation.md) 给出固定的 214 条检索题、70 条工具参数回放和 20 条引用检查，以及同一份语料上的版本对照。单元测试使用临时目录和虚构数据，缺少可选依赖或模型缓存时跳过相关测试。测试及评测无需模型 API 密钥。

## 许可

项目代码采用 [MIT 许可证](LICENSE)。第三方依赖、模型和自行准备的数据分别遵循各自的许可条件。
