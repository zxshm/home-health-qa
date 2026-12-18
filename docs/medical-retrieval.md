# 私人医学检索与核验

## 用户如何核对答案

在知安的健康对话中提问。展开「查看查询过程」可以看到本地候选数、补查动作、读过的文献编号和核验情况。展开「参考资料」，再点开某条结论，可以看到它对应的本地中文摘要片段或论文英文摘要片段。中文摘要由项目整理，点击「打开来源网站」可查看实际出处。原网站可能更新。

同一段回答可以包含用户自述、工具计算、有出处的医学事实以及基础原理。没有直接来源的低风险解释单列在「通用解释」。不从人群研究推断个人携带某种基因变异。当前系统不能替代医生诊断，也没有能力穷尽所有已发表研究。

## 在线路径

1. [模型工具循环](../compete/consult_skills.py)根据本轮问题选择技能。只有在授权范围内才可查个人资料。模型调用 `search_knowledge` 时，以原问题查中文库并用简短英文医学概念检索扩展库。它可用 `lookup_topic` 改写或拆分主题，最多补查两次。模型自行选择结束、追问或调用下一项工具。
2. [医学索引](../compete/medical_index.py)将 108 条内置公开问答合并到内存，使用 SQLite FTS5 的 BM25 和可选的多语言 MiniLM 向量。标题和别名向量与问答向量相加后归一化，以 FAISS 检索。候选按排名倒数融合，并结合标题重合、语义相似度和适用条件筛选。每次最多向模型返回四条。分数只反映检索相关性。
3. 需要论文时，模型可用 `search_pubmed` 查询 [Europe PMC](https://europepmc.org/RestfulWebService) 的 PubMed 条目，最多两次工具查询。临时连接故障或部分网关错误可在预算内用同一检索式重试一次。模型先看题名、出版年、文献类型及 PMID，再用 `read_abstract` 选择本轮返回的摘要，最多三篇。只读标题的论文不能进入引用。连接超时、词表未通过或空结果会在过程或工具反馈中说明。摘要有长度限制，部分仅显示首尾片段。系统不抓取任意网址，不提供全文检索或系统综述。
4. [逐句复核](../compete/medical_review.py)将问题、草稿、候选片段、相关个人线索与工具计算交给同一服务的另一次模型请求。每句独立标注为有来源、个人事实、通用原理、局限与交流、反驳或不足。程序检查来源和片段编号、数字与含数字的标识符，从本轮材料中取回所选句子。核验未通过可重写一次，仍有问题时可以只展示有支持的本地摘要或英文摘要片段。没有可核实的片段时提示未能核实。
5. 未经核实的候选不会自动出现在综合回答的引用中。药品标签、固定计算、紧急提示以及本机模式有各自的处理路径。旧版专项问答继续使用基础索引与原有核验逻辑。

模型仍可能误解文章和适用人群。自动核验只能减少部分错误，不能证明内容正确。原文复核、撤稿检查和本地摘要人工维护仍有必要。新收录的六条资料包含来源、类别、适用范围、定位和核对日期。原有条目的元数据尚不完整。

## 扩展医学库

在项目根目录安装依赖，构建完成后重启服务。首次构建会下载公开语料及多语言向量模型。原始数据与索引存放在被 Git 忽略的本机目录，不随源码分发。

    python -m pip install -r compete/requirements-onnx.txt
    python -B -X utf8 compete/build_medical_corpus.py
    python -B -X utf8 tests/evaluate_corpus.py

| 资料 | 正文片段数 | 取材范围 |
| --- | ---: | --- |
| [MedlinePlus](https://medlineplus.gov/xml.html) | 2,430 | 2026-12-17 英文健康主题摘要，保留标题、同义词和官方网址 |
| [MedQuAD](https://github.com/abachaa/MedQuAD) | 20,659 | GARD、GHR、NIDDK、NINDS、NHLBI、CancerGov、CDC 的历史问答 |
| 合计 | 23,089 | 18,259,902 个英文正文字符，5,456 个去重网址 |

另有 108 条中文问答，回答正文 5,830 个字符，共 103 个网址。合计 23,197 个检索单元，包含同一网页的不同片段。论文通过外部服务按需补查，未计入本机规模。64,303 个英文检索词只用于限制联网查询输入。

[构建脚本](../compete/build_medical_corpus.py) 校验下载摘要，剔除空答案、纯导航、重复或过短片段，对长文分段。使用 SQLite FTS5 和可选 FAISS 向量检索，编码对象为标题和每段开头的正文。按网页去重后与中文候选合并。可使用 --keyword-only 仅建立关键词索引。正常启动不触发语料下载。未安装扩展库时中文库仍可使用。

更新主题快照时，先在 NLM 官网核实来源、许可和 XML 摘要，再给构建命令同时传入 --topics-date 和 --topics-sha256。更换上游版本须重新统计。旧快照可能下线，校验不符时停止导入，保留已发布的索引。构建后可在「知识与能力」或服务状态的 personal_rag.corpus 查看实际数据。

MedQuAD 按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 标注。引用 Asma Ben Abacha 和 Dina Demner-Fushman，*A Question-Entailment Approach to Question Answering*，BMC Bioinformatics，2019。原集包含已去掉答案的问答，索引仅使用通过筛选的正文。部分遗传学主题链接已改到 MedlinePlus Genetics，历史链接可能失效。2019 表示语料版本，不能当作指南更新日期。MedlinePlus 资料使用遵循 [NLM 使用说明](https://medlineplus.gov/about/using/usingcontent/)。转载时须另行核对第三方权利。

[检索冒烟测试](../tests/evaluate_corpus.py) 提供固定中文问题和英文主题词，检查前四条中是否有预期英文标题。本机结果为首位 6/20，前四位 19/20。中文候选优先占位，干眼问题没有对应的英文标题命中。该测试不含模型翻译和最终回答，不能当作医学准确率或独立盲测。

## 运行与隐私

- 正常启动不下载模型或词表。查看 `/api/health` 的 `personal_rag` 可确认私人助手的文档数、向量状态、医学主题词数量和文献服务开关。`rag_status` 用于旧版专项问答。
- 可安装 `compete/requirements-onnx.txt` 中的依赖，再在项目根目录运行下方命令。第一条仅下载并校验固定版本的模型文件。第二条从 [NLM](https://www.nlm.nih.gov/databases/download/mesh.html) 下载并校验 2026 年 MeSH 描述词文件，在本机生成英文词表，收录部分分类的英文单词，另有少量补充词。词表是检索输入限制，词数不等于医学知识条数。缓存不放入仓库。重启服务后生效。
- 缺少模型时自动使用 BM25。设置 `MEDICAL_DENSE=0` 可关闭向量检索，`MEDICAL_MIN_COSINE` 默认为 0.40。没有 MeSH 缓存时使用内置的基础检索词表。
- 在线对话默认允许补查。向 Europe PMC 只提交通过本机词表检查的 2 至 6 个英文词和固定检索参数。词表无法消除健康主题、网络地址和歧义词的隐私风险。关闭「允许补查 PubMed 文献」可停用本浏览器中的文献查询。`MEDICAL_LITERATURE=0` 可在服务端关闭。后台定时任务不提供这个工具。
- 关闭文献查询后，联网回答仍可能将提问和授权的相关片段发送到已选模型服务。完全不想联网时选择「仅本机」。私人文档使用单独的加密存储和临时检索，公开索引不包含它们。

```powershell
python -B -X utf8 -c "import sys; sys.path.insert(0,'compete'); import embedding; embedding.model_files(download=True)"
python -B -X utf8 compete/medical_terms_index.py
```

## 本地复验

```powershell
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
python -B -X utf8 tests/evaluate_medical.py
python -B -X utf8 tests/check_mini.py
```

2026 年 12 月 18 日，使用同一份 108 条资料与相同的候选数量上限，比较两种配置。目标覆盖要求前四条候选包含全部预期标题，无关留空要求没有候选。两组题均参与过调试，不属于独立盲测。

| 检索配置 | 目标覆盖 | 无关或超范围留空 |
|---|---:|---:|
| BM25 与文本筛选 | 32/35 | 11/13 |
| BM25 + FAISS 与混合筛选 | 35/35 | 13/13 |

两种配置的筛选条件随语义信号变化。结果只衡量这些样例上的检索表现，不能用来估计医学准确率，或推出相对单一大模型的整体收益。

下列脚本需要本机已登记的百炼凭据，调用会计费。两者分别使用独立的临时会话或档案，问题为公开示例或虚构数据。医学脚本还会向 Europe PMC 检索论文。论文排序、网络可用性和模型输出可能变化，运行后需要阅读答案和引用。

```powershell
python -B -X utf8 tools/verify_medical.py --aliyun
python -B -X utf8 tools/verify_agent.py --aliyun
```
