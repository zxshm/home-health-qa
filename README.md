# 私人健康咨询与居家健康智能体

从「我最近上课老犯困」这样的日常问题开始。[启动后打开私人咨询](http://127.0.0.1:5000/personal) · [体验步骤和隐私边界](#私人健康咨询)。下方旧版视频展示单独的指标对比任务。

## [▶ 一个问题，三次工具调用 · 1 分 27 秒](https://zxshm.github.io/home-health-qa/)

“我最近两次糖化血红蛋白变化了多少？这项指标反映的是哪段时间的血糖？”

用户没有输入数值。授权后，智能体调用档案查询、指标对比和本地知识库检索工具，选取引用，页面逐步展示调用结果。片尾换成一条不授权查档案的科普问题，对照实际调用记录。

[![观看健康智能体查询本地档案、计算变化并检索科普资料的全过程](https://raw.githubusercontent.com/zxshm/home-health-qa/gh-pages/poster.webp?v=2)](https://zxshm.github.io/home-health-qa/)

[打开播放页](https://zxshm.github.io/home-health-qa/) · [1080p 高清 MP4](https://zxshm.github.io/home-health-qa/demo.mp4?v=2) · 中文配音与字幕，操作与等待时间经剪辑。

<details>
<summary>在本地复现视频中的智能体演示</summary>

按下文说明安装依赖，配置兼容工具调用的模型服务。停止普通后端，运行 `python -X utf8 compete/agent_demo.py` 并打开[工具演示页](http://127.0.0.1:5000/agent-demo)。点击「载入示例档案」，输入上方问题，选择糖化血红蛋白，勾选本次授权并开始任务。

- [独立演示入口](compete/agent_demo.py) 使用临时加密档案和内置科普库，正常退出时清理临时数据库。仅用虚构数据，不接入日常档案。普通 `app.py` 不启用视频演示路由。新版私人咨询有单独的授权入口。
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

## 私人健康咨询

运行上面的 `compete/app.py`，从首页进入[私人健康咨询](http://127.0.0.1:5000/personal)。也可以从微信小程序首页进入「私人健康咨询」。未配置模型时可查本地科普、核对记录、使用固定提示和管理记忆。要生成开放式回答，请按下一节配置支持工具调用的模型。

已在 Windows 本机配置可信凭据客户端、索引和百炼服务的开发者，也可以显式运行 `python -B -X utf8 compete/start_local.py --aliyun`。它只监听本机，使用内置科普库和 qwen-flash，调用可能计费。密钥由本机客户端在进程内读取。请勿安装来历不明的凭据脚本。该方式不影响普通启动。

### 用虚构档案体验

1. 新建档案，输入「请记住我晚上九点喝咖啡」。核对草稿后保存。在「健康档案」中分三个日期录入 `睡眠时长 5 小时`、`睡眠时长 5.5 小时` 和 `睡眠时长 6 小时`。
2. 回到咨询页，勾选「日常习惯」和「相关测量记录」，问「我最近上课总犯困，怎么回事？」。展开资料，核对三次均值 5.50 小时、咖啡习惯和科普原文。再补充「已经两周了，周末好些」。睡眠记录不能证明病因。
3. 点「新咨询」，试试「我想减脂，帮我制订计划」，接着说「我晚上七点后才有空，不喜欢跑步」。将可行的内容编辑成一项行动，确认保存后可以在「管理记忆与打卡」打卡。重新授权「行动计划」，问「我这周计划进展如何？」。按服务器日期统计近七天，每天一次，可撤销当天打卡。编辑计划会重置打卡。没有自动推送。
4. 单独保存虚构的过敏史、病史和用药情况，授权这三类，再问「我头疼，能吃布洛芬吗？」。识别到用药问题时只整理核对清单，未接入药物相互作用数据库。不会据此判断能否服用。
5. 将某次提问核实后保存为「以往咨询」。下次解锁后授权这类记忆，问「之前那个问题又出现了」。请先确认对应的记录，避免把旧情况当成本次结论。

### 查阅资料与就诊小结

私人咨询额外加载 [27 条日常健康资料](compete/knowledge/daily_qa.json)，与原有 26 条基础资料分开维护。日常条目由英国 NHS、美国 CDC 和美国 NHLBI 的公开页面整理成中文摘要，追问由项目编写。原始网站可能更新。无需联网就能在本机匹配相关症状，点击来源才会打开外部网页。单独的「医学问答」和旧版评测仍使用基础库。

- 例如「换季后鼻塞、打喷嚏」会优先匹配鼻炎和环境诱因的相关资料。「在家测血压要注意什么」优先显示测量姿势。识别出打鼾伴憋醒时，页面会提示就医评估。
- 对于已授权的资料，规划模型先看到候选类别和提问，调用一次 `lookup_health` 选择记忆类型、指标代码及是否检索科普。后端逐项检查授权，越权参数会被拒绝。界面上的多个「模型调用」标签可以来自同一次批量查询。没有调用、缺少资料或碰到部分风险时，后端可按规则补查。运动限制在本地复核。
- 网页的「就诊小结」按时间顺序汇总本页已发出的自述，排除助手回复、记忆草稿、紧急提示及对象核对。可自行更正，关闭会清空编辑。若要留存，请解锁后核对并保存为「以往咨询」。内容由用户填写，不能替代病历。
- [日常咨询回归](tests/test_daily.py) 包括 27 道逐主题首条命中检查，以及特殊人群、紧急描述、否定、拒绝越权和遗漏补查等用例。这里检查的是预设案例上的功能行为，不能据此估计临床正确率。

### 资料与回答的边界

- [咨询会话](compete/personal.py) 与其他聊天分开。每个客户端最多保留八个临时咨询，各保留最近四条用户提问，供追问时重新查资料。不会重放以前的模型回答，所以「把你第二条改一下」之类的问题需要补充所指内容。新咨询默认不授权，改变范围、锁定档案或修改资料后须重新提问。其他设备已显示的旧文字无法远程擦除。
- 长期记忆包含个人背景、习惯、病史、过敏史、用药、偏好、目标、以往咨询和行动计划。每档案最多 60 条，每条最多 400 字。用户确认后与打卡信息一同加密存入当前后端，支持编辑和删除。解锁时管理界面可显示全部记忆；咨询按勾选类别和问题在后端筛选，最多取十条相关记忆。测量按项目、单位和来源分组，每组最多七次，同日重复不算均值。后台需要在本机解密读取记录才能筛选。
- 小程序可单独选择一种本机历史指标，匹配当前或近期提问时发送最近七条给后端，不自动写入档案。退出页面时重置授权。健康报告页原有的生成报告功能使用独立的数据范围。
- [咨询工具](compete/consultation.py) 只读。配置模型后，本轮提问、最近四条中与本次话题有关的提问、筛选的个人资料和检索片段可能发往模型服务。界面区分模型调用、后端补查、本地处理。一次私人咨询最多请求模型两次。未采纳模型回答时显示本地提示。第三方已经收到的数据无法通过删除本地记忆撤回。
- 私人咨询的科普条目是相关资料。对日常条目会检查部分操作和量化频次，缺少对应依据时回退到本地提示。个人自述和生成建议未经逐句验证。资料筛选、危险症状和用药识别使用有限规则，可能遗漏或误判。涉及其他人请单独新建不授权的咨询。不要将原型用于临床决策。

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

[智能体](compete/health_agent.py) 会先为部分常规科普问题检索资料。模型可再决定调用哪些工具并读取结果，最多执行 3 轮、6 次工具调用，可再请求一次最终回答。使用资料时还可能追加一次核验。后端为本轮设置 90 秒处理预算，网络等待和模型服务端实际运行时间仍受上游影响。

- **计算与对比** 会回查本条消息里的数值、项目、顺序和单位。表述有歧义时请同时写明上次和本次的数据。涉及百分数的绝对差值用百分点表示。工具无法验证用户实际身份、检测条件和报告真伪。
- **查资料** 会附上本轮检索候选。默认开启资料核验，核验通过的科普正文来自本轮选中的知识库短文。请核对原始出处，尤其要留意适用人群、时间与检测条件。
- **提醒** 仅产生草稿，要求本条消息明确写出 `YYYY-MM-DD HH:MM`。网页确认后下载 `.ics`，需自行导入日历。小程序确认后请求系统日历权限。日历只使用固定标题「健康记录」，请勿作为唯一的服药提醒。
- **问答边界** 在默认检索开启时，医学问答和智能体对部分缺少依据的人群、诊疗或用药问题会提示资料不足。少数明确的紧急描述会触发急救提示。两者都使用有限的文字规则，可能漏判或误判。其他模式、禁用检索以及用户上传的自建语料需要额外审查。

### 回答如何核对资料

默认使用 `EVIDENCE_REVIEW=auto`。在检索可用且本轮开启检索时，「医学问答」和取得参考片段的「健康智能体」使用[资料核验](compete/answer_review.py)。可以在 `/api/health` 查看 `evidence_review`。如需对照旧回答流程，设置 `$env:EVIDENCE_REVIEW = "off"` 后重启，检索与工具校验仍使用新版。

- 默认内置库的「医学问答」首轮直接输入完整标题，可免模型返回对应短文。首轮短陈述会判断资料支持、反驳还是不足。明确的多问尽量逐问选取资料，允许其中一问单独提示缺少依据。
- 其他有资料的问答可先生成草稿，再用相同的模型服务一次核对多句。该步骤会发送本轮问题、草稿和候选片段，可能多一次付费调用，正文要等核验完成后才能看到。超时或格式异常时隐藏草稿。
- 最终展示所选知识库条目的原文及编号。内置条目是整理过的中文科普摘要。模型仍可能选错资料或遗漏条件。关闭检索、传入 `"use_rag": false`、未取得参考片段的工具任务和其他问答模式不提供这种逐句核验。

## 健康档案与图片识别

[个人档案](compete/profiles.py) 与即时聊天分开。代号 2 至 64 个字符，独立口令 10 至 200 个字符。请使用随机代号、长且不复用的口令。代号会进行字符归一化并忽略大小写。口令不可找回。

- 目前有 [24 个指标](compete/medical_terms.py)，支持手工录入、粘贴文字、可选图片识别、编辑和删除。文字提取按行处理，缺少单位、存在多项或数值不明确时可能跳过。同一批最多保存 80 条，每个档案最多 2000 条。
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

基础知识库内置 [26 条中文科普问答](compete/knowledge/public_qa.json)，根据世界卫生组织、美国 CDC、MedlinePlus 和美国 NIGMS 共 23 个公开来源整理。内容覆盖部分检查指标、饮食、运动和睡眠等主题，未经临床验证。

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
| `POST /api/chat/stream` | 同样的输入，返回 SSE。事件包括 `progress`、`step`、`content`、`done` 或 `error`。遇到 `replace: true` 时替换已有文字，以结束事件为准 |
| `GET /api/profile`、`POST /api/profile` | 查询解锁状态和指标字典，或执行 `create`、`unlock`、`lock` |
| `POST /api/ocr`、`POST /api/report/preview` | 分别接收表单文件 `image` 和 JSON 文本字段 `text`，只返回识别结果或待核对草稿 |
| `GET /api/records`、`POST /api/records`、`PUT /api/records/<id>`、`DELETE /api/records/<id>` | 读取、添加、编辑和删除。写操作要求已解锁并显式提交 `confirmed: true` |
| `POST /api/records/draft` | 接收两个记录编号 `ids`，只生成问题草稿 |

```powershell
$body = @{query = "HbA1c"; top_k = 3} | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:5000/api/rag/search' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

- 单次问答可传 `"use_rag": false`。`steps`、`references`、`draft` 和 `evidence` 表示工具摘要、参考资料、提醒草稿与依据状态。`numbered` 表示编号可对应，`candidates` 表示仅有候选，`insufficient` 表示依据不足，`invalid` 表示引用编号未通过，`urgent` 表示触发紧急提示，`none` 表示没有本轮引用。
- 核验流程新增 `excerpt`（直接摘录）、`comparison`（陈述核对）、`reviewed`（对照后展示）、`partial`（仅部分有依据）、`review_failed`（核验未完成）。`review` 可包含陈述关系、分问所选来源或逐句统计，详见[核验与优化报告](docs/evidence-review.md)。
- [网页](compete/templates/index.html) 使用本地脚本渲染基础 Markdown，支持流式回答与停止接收。部分回答需要等工具或编号检查后再显示。停止接收无法保证上游立即停止运行或停止计费。
- 在微信开发者工具中导入 [小程序](miniprogram/)。默认使用测试标识 `touristappid`，[接口地址](miniprogram/app.js) 指向电脑本机。真机上的 `127.0.0.1` 指向手机自身，调试请使用自己的 AppID、受保护的 HTTPS 后端及微信合法域名。小程序主对话目前使用普通 JSON 请求。

## 隐私与部署边界

- 默认仅限本机开发。公开演示没有全站登录、访问配额或完整的服务防护。不要直接暴露到公网或多人共用网络。配置远程后端时需要加密传输、身份验证和访问控制。应关闭调试模式，避免记录请求正文和凭据。
- 浏览器使用 HttpOnly、SameSite=Strict 会话 Cookie，HTTPS 下设置 Secure。小程序使用内存里的 `X-Health-Session` 和 `X-Health-Client: mini`。多轮会话需要同时保留客户端会话和 `session_id`。后端会话、聊天和用药计划接口使用单进程内存，闲置约一小时后失效，重启清空。新建、解锁或锁定档案会更换当前客户端会话。其他设备需分别锁定。
- [新档案](compete/templates/records.html) 保存主动确认的指标、记忆和打卡信息，重启后仍在。锁定不会删除记录。原小程序「健康管理」和「用药计划」使用的手机本地数据独立保存，不会自动迁移到新档案，锁定新档案也不会隐藏这些旧数据。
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

[评测说明](docs/evaluation.md) 给出固定的 214 条检索题、70 条工具参数回放和 20 条引用检查，以及同一份语料上的版本对照。单元测试使用临时目录和虚构数据，缺少可选依赖或模型缓存时跳过相关测试。以上命令无需模型 API 密钥。

[核验与优化报告](docs/evidence-review.md) 给出新版与冻结基准的同题对照、真实模型复测、失败样例和运行成本。离线运行 `python -B -X utf8 tests/evaluate_upgrade.py` 对照检索和工具，已缓存向量模型时可加 `--onnx`。用 `python -B -X utf8 tests/evaluate_review.py --qa` 查看合成评测数量，只有加上 `--run` 才会请求配置的模型并可能计费。

以下为优化前的历史结果。[消融实验报告](docs/ablation/README.md) 把 214 道旧题和 130 道新题分开，逐题对照 21 种检索配置，另有 30 条新工具样本和两轮模型复测。新口语题首条命中从默认轻量版的 17/26 提高到完整混合版的 21/26。新双主题题中，医学重排使完整命中从 24/26 降到 20/26。52 道主题相关却缺少所问细节的新题均返回了候选，需要核对直接证据。下载仓库后可以离线打开[交互报告](docs/ablation/index.html)，查看各题的候选变化与错误案例。

## 许可

项目代码采用 [MIT 许可证](LICENSE)。第三方依赖、模型和自行准备的数据分别遵循各自的许可条件。
