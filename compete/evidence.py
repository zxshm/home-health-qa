"""检索质量与引用边界。规则用于保守筛选，不能证明临床结论正确。"""
import re

from medical_terms import CATALOG, find_indicators, normalize

# 问题与候选使用相同归一化方式。短问句的口语表达可补充标准术语。
SYNONYMS = (
    ("贫血", r"贫血|缺铁"),
    ("糖尿病", r"糖尿病"),
    ("感冒", r"普通感冒|着凉感冒|感冒和|感冒跟"),
    ("改善睡眠", r"改善睡眠|睡眠习惯|助眠"),
    ("肥胖", r"长胖|变胖|发胖|超重|肥胖"),
    ("运动", r"体育活动|锻炼|身体活动|运动|多动一动"),
    ("健康饮食", r"三餐|饮食|膳食|吃得均衡"),
    ("睡眠习惯", r"入睡|睡前|睡不好|失眠|起床"),
    ("生物钟", r"昼夜|节律|生物钟|光照|内部时钟"),
    ("体质指数", r"体脂率|身体质量指数|体重指数"),
    ("流感", r"流行性感冒|流感"),
    ("传播", r"传给|传染|感染的机会|传播"),
    ("高血压", r"血压[偏升]?高|血压升高|量血压|测血压|高血压"),
    ("糖化血红蛋白", r"糖化|几个月.{0,5}血糖|长期.{0,4}血糖"),
    ("血脂", r"胆固醇|血脂|高密度|低密度"),
    ("血常规", r"全血细胞计数|血常规|\bcbc\b"),
    ("食盐", r"吃盐|食盐|限盐|克盐|含钠|钠摄入|钠盐|盐的|减盐"),
    ("参考范围", r"参考值|参考范围|参考区间|正常值|正常区间"),
    ("风险", r"家族史|危险因素|风险因素|更容易|风险|可能性"),
    ("预防", r"预防|避免发生|降低.{0,8}可能性|防止"),
    ("心血管", r"心血管|心脏病"),
)
# 在候选片段中单独核对问题中的关键限定，不用排名分判断答案可信度。
QUALIFIERS = (
    ("儿童", r"儿童|新生儿|婴幼儿|宝宝|小孩|孩子|小学|青少年|[一二三四五六七八九十\d]+岁(?:的)?(?:小|男|女|儿)"),
    ("妊娠", r"怀孕|孕期|妊娠|孕妇|孕妈|哺乳"),
    ("诊断标准", r"诊断标准|上限|下限|阈值|(?:正常范围|参考范围|参考区间|正常值|参考值).{0,8}(?:多少|几到几|是多少|多大)|多高要|多少有危险|分期|几期|确诊"),
    ("个体判断", r"要不要.{0,6}(?:去医院|治疗)|[需该得]要?.{0,4}去医院|怎么治|偏[高低].{0,6}怎么办|[0-9].{0,8}(?:正常吗|代表健康|严重吗|危险吗)|能不能确诊|(?:咳嗽|发烧|口渴|乏力|头晕|疼痛|胸闷).{0,7}(?:就是|是不是|一定是)"),
    ("活动限制", r"(?:感染|感冒|发烧|生病|手术).{0,10}(?:跑步|锻炼|健身|运动)"),
    ("药物", r"用药|服药|吃药|输液|药量|药物|减重针|补充甲状腺素|胰岛素剂量|抗生素|补铁|补多少铁|停药|停降压药|降压药|药降|哪些药|处方|疗程|剂量|头孢|降糖药|抗凝药|副作用|药物相互作用"),
    ("急症处理", r"急救|紧急处理|低血糖|昏迷|休克"),
    ("接种安排", r"几针|加强针|接种间隔|多久.{0,5}抗体"),
    ("睡眠呼吸", r"睡眠呼吸|打鼾|打呼噜"),
    ("轮班", r"倒班|夜班|轮班"),
    ("感染类型", r"细菌感染|病毒感染|细菌还是病毒"),
    ("甲状腺结节", r"结节|ti-?rads"),
    ("饮食限制", r"咖啡|海鲜|牛奶|鸡蛋|啤酒|蛋白质|忌口|(?:能|可以|适合|应该|可不可以)(?:吃|喝)(?!水|白水)"),
    ("仪器", r"血糖仪|血压计|操作步骤"),
    ("证明", r"入职|证明|报销|医保"),
)

INSUFFICIENT = "现有资料没有直接覆盖这个问题，无法据此给出结论。请补充具体情况，涉及诊断、用药或治疗请咨询医生或药师。"


def rewrite(text):
    text = normalize(text)
    text = re.sub(r"(?<![a-z])(?:糖尿病\s*)?(?:1|i|一)\s*型(?:糖尿病)?", "一型糖尿病", text)
    text = re.sub(r"(?:糖尿病\s*)?(?:2|ii|二)\s*型(?:糖尿病)?", "二型糖尿病", text)
    return text.replace("流行性感冒", "流感").replace("一定是", "").replace("一定会", "")


def concepts(text):
    return {label for label, pattern in SYNONYMS if re.search(pattern, text)}


def expanded_query(query):
    text = rewrite(query)
    codes = list(dict.fromkeys(code for _, _, code in find_indicators(text)))
    aliases = " ".join(code + " " + CATALOG[code][0] for code in codes)
    return aliases + " " + " ".join(sorted(concepts(text))) + " " + text


def urgent_notice(query):
    """只提示少量紧急描述。逐个检查，避免一句否定掩盖另一句明确的危险信号。"""
    symptoms = (r"呼吸困难|喘不上气|无法呼吸|不能呼吸|意识不清|昏迷不醒|胸痛|口角歪斜|"
                r"一侧肢体无力|失去意识|叫不醒|呼吸停止")
    for clause in re.split(r"[，,。；;！!？?\n]|但是|不过|然而|可是|但", normalize(query)):
        for match in re.finditer(symptoms, clause):
            prefix = clause[:match.start()].strip()
            if re.search(r"(?:没有|否认|未见|未出现|未感到|并无|无|不是|不伴有?)(?:明显|持续|剧烈|严重|任何|出现|发生|\s)*$", prefix):
                continue
            if re.search(r"假如|如果|比如|假设|举例|什么是|如何预防", prefix):
                continue
            if (not prefix or re.search(r"突然|现在|正在|已经|持续|剧烈|严重|急性|我|家人|症状|出现|患者|感觉|今天|刚才|刚刚|突然间", prefix[-16:])
                    or match[0] in {"叫不醒", "呼吸停止", "无法呼吸", "不能呼吸", "昏迷不醒", "失去意识"}):
                return "这些描述可能涉及紧急情况。请立即联系当地急救服务（中国大陆拨打 120），不要等待在线分析。"
    return ""


def constraints(query):
    text = normalize(query)
    return [(label, regex) for label, regex in QUALIFIERS if re.search(regex, text)]


def supported(query, hit):
    """检查限定词是否有文本依据，避免把同类项目或其他人群的内容当作直接证据。"""
    text = normalize(hit["question"] + " " + hit["answer"])
    if re.search("空腹|禁食", query) and not re.search("空腹|禁食", text):
        # 多项目问题中，空腹限制仅作用于关联项目。
        codes = {c for _, _, c in find_indicators(query)}
        if "FPG" not in codes or not (codes - {"FPG"}).intersection(c for _, _, c in find_indicators(text)):
            return False
    for _, regex in constraints(query):
        if not re.search(regex, text):
            return False
    return True


def rerank(query, hits, top_k):
    text = rewrite(query)
    wanted = {code for _, _, code in find_indicators(text)}
    topics = concepts(text)
    requested = set(re.findall(r"[a-z][a-z0-9-]+", text))
    scored = []
    for order, hit in enumerate(hits):
        if not supported(query, hit):
            continue
        title = rewrite(hit["question"] + " " + hit.get("keywords", ""))
        codes = {code for _, _, code in find_indicators(title)}
        overlap = codes & wanted
        markers = set(re.findall(r"[a-z][a-z0-9-]+", title)) & requested
        common = concepts(title) & topics
        # 医学缩写和明确的指标优先；仅匹配“化验单”等泛词不构成依据。
        if wanted and not overlap and not markers and not common:
            continue
        if "一型" in text and "二型" not in text and "二型" in title and "一型" not in title:
            continue
        score = 8 * len(markers) + 5 * len(overlap) + 2 * len(common)
        if "二型" in text and "一型" not in text and "一型" in title:
            score -= 3
        if "一型" in text and "一型" in title:
            score += 3
        if "普通感冒" in text and "普通感冒" in title:
            score += 3
        if "流感" in text and "感冒" not in text and "普通感冒" in title:
            score -= 3
        if "感冒" in text and "流感" not in text and "感冒" not in title:
            continue
        if "空腹" in text and "血脂" in text and "血脂" not in title:
            continue
        if title.startswith(text) and len(text) >= 3:
            score += 1
        scored.append((score, -order, hit))
    scored.sort(reverse=True)
    if scored and scored[0][0] > 0:
        scored = [row for row in scored if row[0] > 0]
    return [row[2] for row in scored[:top_k]]


CITATION = re.compile(r"[\[【]\s*([0-9]+(?:\s*[,，、–-]\s*[0-9]+)*)\s*[\]】]")
OPEN_CITATION = re.compile(r"[\[【]\s*\d[\s\d,，、–\-]*$")


def verify_citations(text, refs):
    """核验序号是否存在；有误时整段回退，不替模型改派来源。"""
    groups = CITATION.findall(text)
    digits = [n for group in groups for n in re.findall(r"\d+", group)]
    invalid = OPEN_CITATION.search(text) or any(len(n) > 5 or not 1 <= int(n) <= len(refs) for n in digits)
    if invalid or any(int(a) > int(b) for group in groups
                      for a, b in re.findall(r"(\d+)\s*[-–]\s*(\d+)", group)):
        return "回答引用了本轮资料中不存在的编号，已停止展示。请核对原文或重新提问。", "invalid"
    if digits:
        return text, "numbered"
    return text, "candidates" if refs else "none"


def as_reference(hit):
    return {key: hit.get(key, "") for key in ("question", "source", "url", "answer")}
