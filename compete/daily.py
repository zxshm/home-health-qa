"""私人咨询专用的生活健康资料。只根据当前问题与同一话题的追问匹配。"""
import json
import re
from pathlib import Path

from medical_terms import normalize


LIBRARY = Path(__file__).parent / "knowledge"
DAILY = json.loads((LIBRARY / "daily_qa.json").read_text(encoding="utf8"))
MANAGEMENT = json.loads((LIBRARY / "management_qa.json").read_text(encoding="utf8"))
PRIMARY = json.loads((LIBRARY / "primary_care.json").read_text(encoding="utf8"))
TOPICS = DAILY + MANAGEMENT + PRIMARY
# 疾病结论、儿童和孕期等问题不能套用普通成人自护建议。
SPECIAL = re.compile(r"小孩|儿童|小朋友|宝宝|婴|幼儿|孕|哺乳|新生儿|确诊|是不是得了|是不是患|术后|处方|剂量|吃药|用药|(?<![0-9一二三四五六七八九十两百])(?:[0-9]|1[0-7]|[一二三四五六七八九两]|十[一二三四五六七]?)岁")
DANGER = re.compile(r"(?:突然|突发).{0,4}(?:听力下降|听不见|剧烈腹痛|一侧无力)|(?:舌头|嘴唇|咽喉|喉咙).{0,4}(?:突然肿|肿起来|肿大)|"
                    r"(?:中暑|高温).{0,10}(?:意识不清|意识模糊|抽搐)|喷射性出血|出血不止|止不住血|(?:鼻血|出血|流血).{0,4}止不住|"
                    r"(?:突然|突发|一下子).{0,8}(?:剧烈头[疼痛]|头[疼痛](?:欲裂|得(?:非常|很)?厉害|得要命|(?:非常|很)?剧烈))|"
                    r"(?:头[疼痛]|脑袋疼).{0,5}(?:突然|一下子).{0,4}(?:剧烈|炸开|要爆炸)|"
                    r"无法吞咽|吞不下口水|呕血|吐血|咳出大量血|大小便失禁|会阴麻木|"
                    r"(?:心慌|心悸|心跳很快).{0,14}(?:快晕|要晕|气短|没有缓解|一直不停)|"
                    r"嘴歪|突然.{0,4}(?:说不清话|说话含糊|半边身体无力)")
BREATH = re.compile("憋醒|呼吸暂停|打呼|打鼾|鼾声")
DROWSY = re.compile("犯困|白天困|嗜睡|打瞌睡|特别困|没精神|白天很困|想睡觉|打盹|上课.{0,3}困")


def urgent_daily(question):
    for clause in re.split(r"[。；;！？\n]|但是|不过|但", normalize(question)):
        for match in DANGER.finditer(clause):
            if re.search(r"(?:没有|不伴|否认|并无|未出现)(?:明显|持续)?(?:快晕|要晕|气短)$", match[0]):
                continue
            prefix = re.split("[,，]", clause[:match.start()])[-1].strip()
            if re.search("如果|假设|假如|什么是|如何预防|没有$|否认$|并无$|未出现$|并未$|无$", prefix):
                continue
            return "描述中有需要紧急评估的信号。请立即联系当地急救服务（中国大陆拨打 120），不要等待在线回复。"
    return ""


def matches(topic):
    """要求完整的症状词命中。优先最近一句的具体问题，排除否定和重叠的泛词。"""
    text = normalize(topic)
    if SPECIAL.search(text):
        return []
    found = []
    for item in TOPICS:
        for token in item["keywords"].split():
            start = text.rfind(token)
            if start < 0 or re.search(r"(?:没有|否认|并无|未出现|不再|不是|不伴|无)(?:明显|持续|任何)?$", text[:start]):
                continue
            end = start + len(token)
            # 同句中，具体的睡眠条件比“没精神”等泛化感受更有信息量。
            general = token in {"没精神", "好累", "疲倦", "疲劳", "乏力"}
            rank = (bool(BREATH.search(token)), start > text.rfind("\n"), not general, len(token), end)
            found.append((rank, start, end, item))
    result, spans = [], []
    for _, start, end, item in sorted(found, key=lambda x: x[0], reverse=True):
        if item not in result and not any(start >= a and end <= b for a, b in spans):
            result.append(item)
            spans.append((start, end))
    if not result and DROWSY.search(text) and not re.search("没有|否认|不再", text):
        return [next(item for item in DAILY if "犯困" in item["keywords"])]
    return result[:2]


# 只检查有限种可执行建议及量化频次。通过检查不表示医学事实均有证据。
PROCEDURE = re.compile(r"洗鼻|冲洗鼻腔|鼻腔冲洗|雾化|吸氧|针灸|拔罐|按摩|热敷|冰敷|"
                       r"空气净化器|加湿器|漱口|抗生素|止痛片|褪黑素|保健品|补充剂|滴眼液|喷鼻|"
                       r"深蹲|俯卧撑|平板支撑|跳绳|高强度间歇|断食|生酮饮食")
QUANTITY = re.compile(r"(?:每[天日周晚]|一天|一周|每次)?[0-9一二三四五六七八九十两半]+"
                      r"(?:至|-|~|到)?[0-9一二三四五六七八九十两半]*(?:次|组|分钟|小时|毫升|升|毫克|千卡|克|公里|步)")


def unsupported_action(answer, refs):
    """对照检索片段检查新增操作和量化建议。个人测量回顾不作处方频次处理。"""
    evidence = normalize(" ".join(ref["answer"] for ref in refs))
    for sentence in re.split(r"[。！？；\n]", normalize(answer)):
        if any(match[0] not in evidence for match in PROCEDURE.finditer(sentence)):
            return True
        if re.search(r"建议|尝试|每[天日周晚次]|至少|不超过|控制在|坚持|安排|可先|逐步增加|快走|散步|跑步|运动|训练", sentence):
            if any(match[0] not in evidence for match in QUANTITY.finditer(sentence)):
                return True
    return False


def followup(refs):
    if not refs:
        return ""
    return next((item["followup"] for item in TOPICS if item["question"] == refs[0]["question"]), "")
