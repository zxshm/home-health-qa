"""对话助手的只读工具循环。数据范围、计算、访问校验和写操作都由服务端决定。"""

import json
import re
import time
from datetime import date
from decimal import Decimal

from cryptography.exceptions import InvalidTag

import consultation as qa
import routine
import medical_review
from daily import DROWSY, PRIMARY, followup, matches, unsupported_action
from evidence import as_reference
from health_agent import execute
from measurements import FAMILY, PERSON, MeasurementError, readings, sampling_conditions
from medical_terms import CATALOG, find_indicators

OTHERS = re.compile(
    r"家人|我妈|我爸|对象|老婆|老公|小孩|亲戚|男友|女友|男朋友|女朋友|同桌|邻居|爱人|爷奶|外公|外婆|他人|她们|他们|帮他|帮她|患者|另一个人"
)
COMPARE = re.compile(r"比较|对比|两次|变化|相差|差多少|比.{0,10}(?:高|低|多|少|重|轻)了多少|轻了|瘦了|重了|涨了|降了|差了|减了|增加|下降|变了|变化量")
OVERVIEW = re.compile(
    r"健康周报|身体状况|身体状态|健康情况|健康总结|身体怎么样|健康报告|整体情况|整体怎么样|最近状态"
)
WEEK = re.compile(r"两周|七天|7天|14天|一周|上周|本周|这周|趋势|周报|曲线|周回顾|画图|走势图|折线图")
BRIEF = re.compile(
    r"就诊小结|就诊摘要|就诊清单|帮我整理.{0,8}(就医|就诊|病情|症状)|(?:去医院|看医生|看病|就诊|就医).{0,12}(整理|带什么|准备什么|怎么说)"
)
OLD = re.compile(r"上次|以前|之前|还有印象|又犯|还记得|接着上回|复发|上回|老问题|历史咨询")
GENERAL = re.compile(
    r"什么是|是什么|如何预防|有什么区别|有哪些好处|怎么测量|反映多长时间|只查科普|一般来说"
)
def other(text):
    return FAMILY.search(text) or PERSON.search(text) or OTHERS.search(text)


def result(mode, answer, **extra):
    return dict(mode=mode, answer=answer, trace=[], facts=[], references=[], charts=[], **extra)


def subject(question, history):
    if (
        re.search("换个|换一个|顺便|另一个|无关|新问题", question)
        or GENERAL.search(question)
        or OVERVIEW.search(question)
        or OLD.search(question)
        or find_indicators(question)
        or re.search("瘦了|胖了|血压|周报|回顾|制订|制定", question)
        or re.search("运动|锻炼|健身|跑步|饮食|睡眠|血糖|血脂", question)
        and not re.search("那|还是|也会|继续|计划怎么|接着|怎么办才", question)
    ):
        return question
    if history and (
        re.match(
            "^(那|怎么改善|为什么|是的|没有|对的|这几天|最近考试|考试周|周末|已经|持续|还是|有时|大概|帮我安排|可以给我|帮我调整|我一般|我要去医院)",
            question,
        )
        or not re.search("睡|困|运动|习惯|饮食|减|血|疼|痛|不适", question)
        and len(question) < 16
    ):
        if not (qa.MED.search(question) or find_indicators(question) or GENERAL.search(question)):
            return "\n".join(history[-1:] + [question])
    return qa.route(question, history)


def relevant(text, query):
    label = routine.topic_for(query)[0]
    if label != "日常" and routine.topic_for(text)[0] == label:
        return True
    if qa.SLEEP.search(query) and re.search(
        "休息|课|复习|考试|轮班|夜班|晚上|几点|凌晨|茶|咖啡|醒|困|睡|加班", text
    ):
        return True
    if qa.FIT.search(query) and (
        qa.FIT.search(text)
        or qa.LIMIT.search(text)
        or re.search("散步|慢走|游泳|晚饭|有空|时间|膝|骑车|饮食", text)
    ):
        return True
    words = set(re.findall(r"[\u4e00-\u9fa5]{2,}", query))
    return any(
        w[i : i + 2] in text
        and w[i : i + 2]
        not in {"最近", "今天", "之前", "一下", "什么", "怎么", "我的", "以前", "现在", "上次"}
        for w in words
        for i in range(len(w) - 1)
    )


def week_text(report):
    parts = []
    for group in report["series"]:
        line = []
        for period, key in (("近七天", "recent"), ("前七天", "previous")):
            stat = group[key]
            line.append(
                f"{period}平均 {stat['average']:g} {group['unit']}（{stat['count']} 天）"
                if stat["count"]
                else period + "没有记录"
            )
        parts.append(report["name"] + "，" + "，".join(line) + "。")
    return parts


def difference(code, rows):
    name = CATALOG[code][0]
    if len(rows) < 2:
        return name + "还缺少两次可比较的测量。"
    a, b = rows[1], rows[0]
    if a["date"] == b["date"] or (len(rows) > 2 and rows[2]["date"] == a["date"]):
        return name + "有同日多次测量，请先说明要比较的两次。"
    if a["unit"] != b["unit"]:
        return name + "最近两次的单位不同，请先核实。"
    unit = a["unit"]
    delta = Decimal(b["value"]) - Decimal(a["value"])
    change = (
        "不变"
        if not delta
        else ("上升" if delta > 0 else "下降") + f" {abs(delta):f} " + ("个百分点" if unit == "%" else unit)
    )
    return f"{name}从 {a['date']} 的 {a['value']} {unit} 到 {b['date']} 的 {b['value']} {unit}，{change}。"


def inline_math(question):
    values = readings(question)
    if not values:
        return []
    lines = []
    if re.search(r"bmi|体质指数", question, re.I):
        size = {code: float(n) for code, n, _, _ in values}
        if {"HEIGHT", "WEIGHT"} <= size.keys():
            try:
                lines.append(
                    execute(
                        "calculate_bmi",
                        dict(height_cm=size["HEIGHT"], weight_kg=size["WEIGHT"]),
                        question,
                        None,
                        [],
                    )[1]
                )
            except ValueError:
                lines.append("请核对身高、体重和单位。")
    if COMPARE.search(question):
        for code in sorted({c for c, _, _, _ in values}):
            pair = sorted([v for v in values if v[0] == code], key=lambda v: v[3])
            if len(pair) != 2:
                continue
            a, b = pair
            try:
                data = dict(
                    previous_code=code,
                    current_code=code,
                    previous=float(a[1]),
                    current=float(b[1]),
                    previous_unit=a[2],
                    current_unit=b[2],
                )
                lines.append(execute("compare_measurements", data, question, None, [])[1])
            except MeasurementError as e:
                lines.append(str(e))
    return lines


def unsupported_detail(answer, refs, charts):
    """拦住无来源的时间建议，以及将单日测量说成整周状态的表述。"""
    evidence = " ".join(r["answer"] for r in refs)
    for line in re.split(r"[。！？；\n]", answer):
        if re.search(
            "建议|尝试|提前|控制|避免|最好|尽量|应该|改为|改到|固定|不要|不晚于|改在|调整到|推迟|之前|以后|之后|前喝|后喝",
            line,
        ):
            times = re.findall(
                r"(?:早上|上午|中午|下午|傍晚|夜间|晚上|凌晨)?(?:\d{1,2}|[一二三四五六七八九十两]+)(?:点半?|时整|[:：]\d{2})",
                line,
            )
            if any(t not in evidence for t in times):
                return True
    partial = any(0 < g["recent"]["count"] < 7 for chart in charts for g in chart["series"])
    return (
        partial
        and bool(re.search("近[七7]天|最近[七7]天|这周|这一周|本周|一周平均", answer))
        and not re.search(
            r"(?:记录|仅有|只有|共测|测了|样本).{0,5}[1-6一二两三四五六]天|[1-6一二两三四五六]天(?:有|的)?记录",
            answer,
        )
    )


class Research:
    """允许模型读上一步的真实结果后再次选工具。代码只提供授权过的候选参数。"""

    def __init__(self, question, topic, scope, notes, records, search, model, check, emit):
        self.q, self.topic, self.scope = question, topic, scope
        self.notes, self.records, self.search, self.model = notes, records, search, model
        self.check, self.emit = check, emit
        self.facts, self.refs, self.charts, self.trace, self.math = [], [], [], [], []
        self.read, self.visited = {}, set()
        self.can_search = bool(search)
        self.searched = self.allow_literature = False
        self.background_claims = []
        self.verified_refs = []
        self.supported_candidates = []
        self.messages = []
        self.end = time.monotonic() + 48
        self.limit = False
        self.plan_draft = None
        if model:
            # 在线时只设置访问边界。要查哪项、是否比较、何时结束均由技能循环决定。
            self.compare = self.chart_request = self.overview = False
            self.direct = set()
            self.codes = set(CATALOG) if "records" in scope else set()
            self.kinds = set(scope) & set(qa.KINDS)
            if GENERAL.search(question) and "我" not in question:
                self.codes.clear()
                self.kinds.clear()
            return
        self.overview = bool(OVERVIEW.search(question))
        self.compare = bool(
            COMPARE.search(question) and not WEEK.search(question) and not qa.PLAN.search(question)
        )
        self.direct = {c for _, _, c in find_indicators(topic)}
        if re.search("瘦了|轻了|体重|胖了|体重减", topic):
            self.direct.add("WEIGHT")
        if "血压" in topic:
            self.direct.update(("SBP", "DBP"))
        self.kinds, self.codes = qa.needs(topic)
        if self.overview:
            self.codes.update(("WEIGHT", "SLEEP", "STEPS", "SBP", "DBP", "HEART_RATE"))
            self.kinds.update(("plan", "goal", "habit"))
        if OLD.search(question):
            self.kinds.add("past")
        if qa.SLEEP.search(topic):
            self.kinds.update(("plan", "goal"))
        if qa.FIT.search(topic):
            self.codes.add("STEPS")
        if qa.progress_only(question):
            self.codes.clear()
        if "BMI" in self.direct:
            self.codes.update(("WEIGHT", "HEIGHT"))
        self.codes.update(self.direct)
        if GENERAL.search(question) and not re.search(
            "我的|最近两次|结合|根据我|自己|帮我对比|我上次", question
        ):
            self.codes.clear()
            self.kinds.clear()
        if "records" not in scope:
            self.codes.clear()
        if (
            self.compare
            and "records" in scope
            and self.direct
            and "BMI" not in self.direct
            and not re.search("建议|为什么|怎么办|原因|调整|如何|怎么改善|习惯|计划", question)
        ):
            self.kinds.clear()
            self.codes = self.direct.copy()
        self.kinds &= scope
        self.chart_request = bool(WEEK.search(question) and not qa.PLAN.search(question) or self.overview)

    def step(self, label):
        self.trace.append(label)
        self.emit(label)

    def run(self, name, code=None, origin="本地"):
        self.check()
        if (name, code) in self.visited:
            return []
        self.visited.add((name, code))
        lines = []
        if name in ("recall_memory", "search_consultations"):
            past = name == "search_consultations"
            rows = [n for n in self.notes() if n["kind"] in self.kinds and (n["kind"] == "past") == past]
            chosen = [
                n
                for n in rows
                if self.overview
                or (qa.FIT.search(self.topic) and n.get("semantic") in ("commute","work","availability","setting","movement","goal"))
                or (qa.SLEEP.search(self.topic) and n.get("semantic") in ("sleep","rest","work"))
                or (qa.FOOD.search(self.topic) and n.get("semantic") in ("food","meal"))
                or relevant(n["text"], self.topic)
                or (
                    n["kind"] == "plan"
                    and qa.progress_only(self.q)
                    and routine.topic_for(self.q)[0] in ("日常", n["topic"])
                )
                or (n["kind"] == "history" and qa.LIMIT.search(n["text"]) and qa.FIT.search(self.topic))
            ]
            if (
                past
                and not chosen
                and OLD.search(self.q)
                and not (qa.FIT.search(self.q) or qa.SLEEP.search(self.q) or self.direct)
            ):
                chosen = rows[:1]
            self.limit |= bool(qa.FIT.search(self.topic) and any(qa.LIMIT.search(n["text"]) for n in rows))
            lines = qa.recall(chosen[:6], self.kinds, self.topic)
            self.step(origin + (" · 以往咨询" if past else " · 相关记忆") + f" {len(lines)} 条")
        elif name == "read_measurements":
            rows = sorted(
                [r for r in self.records() if r["code"] == code], key=lambda r: r["date"], reverse=True
            )
            self.read[code] = rows
            lines = qa.summarize(rows, {code}, "档案")
            self.step(f"{origin} · 查询{CATALOG[code][0]}，找到 {len(rows)} 条")
        elif name == "analyze_trend":
            chart = routine.week_report(self.read[code], code)
            lines = week_text(chart)
            if lines:
                self.charts.append(chart)
                self.math.extend(lines)
            self.step(
                origin
                + " · "
                + CATALOG[code][0]
                + "两周趋势"
                + ("，缺失日未计入" if lines else "，近期无记录")
            )
        elif name == "compare_measurements":
            lines = [
                (
                    difference(code, self.read[code])
                    if len(sampling_conditions(self.topic)) <= 1
                    else "测量条件不同，无法直接比较。"
                )
            ]
            self.math.extend(lines)
            self.step(origin + " · 核对日期和单位，比较" + CATALOG[code][0])
        elif name == "search_knowledge":
            if self.model:
                return self.lookup(self.q, origin + " · 本地医学库")
            hits = matches(self.topic)
            queries = [self.q] if not hits else []
            if qa.SLEEP.search(self.topic):
                queries.append("怎样改善睡眠习惯？")
            if qa.FIT.search(self.topic):
                queries.append("规律运动有哪些好处？")
            if qa.FOOD.search(self.topic):
                queries.append("健康饮食有哪些基本原则？")
            if "HBA1C" in self.direct:
                queries.insert(0, "糖化血红蛋白 HbA1c 反映多长时间的血糖？")
            for query in queries[:3]:
                try:
                    hits.extend(self.search(query, top_k=2)[:1])
                except Exception:
                    self.step("本地检索暂时不可用")
            for hit in hits:
                ref = as_reference(hit)
                if ref not in self.refs and len(self.refs) < 4:
                    self.refs.append(ref)
            self.step(f"{origin} · 本地知识库 {len(self.refs)} 条")
            return [dict(title=r["question"], text=r["answer"][:550]) for r in self.refs]
        self.facts.extend(x for x in lines if x not in self.facts)
        return lines

    def lookup(self, query, label, english=""):
        self.searched = True
        try:
            combined = getattr(getattr(self.search, "__self__", None), "search_agent", None)
            rows = combined(query, english) if combined and self.model else self.search(query, top_k=4)
        except Exception:
            self.step("本地医学库暂时不可用")
            return []
        refs = [as_reference(hit) for hit in rows]
        self.refs.extend(r for r in refs if r not in self.refs)
        n = sum(bool(r.get("version")) for r in refs)
        self.step(f"{label} · {len(refs)} 条候选" + (f"（含 {n} 段英文资料）" if n else ""))
        return refs

    def call(self, specs):
        self.check()
        left = self.end - time.monotonic()
        if left <= 0:
            raise TimeoutError
        reply = self.model(list(self.messages), specs, left)
        self.check()
        return reply

    def complete(self):
        """仅本机或在线执行不可用时使用本地查询。"""
        origin = "本地"
        if self.kinds - {"past"}:
            self.run("recall_memory", origin=origin)
        if "past" in self.kinds:
            self.run("search_consultations", origin=origin)
        for code in sorted(self.codes):
            if (
                code not in self.direct
                and not self.overview
                and not self.chart_request
                and code not in ("SLEEP", "STEPS")
                and not (qa.FIT.search(self.q) and code == "WEIGHT" and re.search("减重|减肥|减脂", self.q))
            ):
                continue
            self.run("read_measurements", code, origin)
            if not self.read[code]:
                continue
            if self.compare and code in self.direct:
                self.run("compare_measurements", code, origin)
            if (
                self.chart_request
                or code == "SLEEP"
                or (code in self.direct and self.compare and len(self.read[code]) > 1)
            ):
                self.run("analyze_trend", code, origin)
        if self.can_search and not (
            (self.chart_request or self.compare)
            and self.math
            and not re.search("意思|含义|反映|为什么|科普|多久|解释|代表|建议|怎么办|改善", self.q)
        ):
            self.run("search_knowledge", origin=origin)
        if "BMI" in self.direct and "HEIGHT" in self.codes:
            for code in ("HEIGHT", "WEIGHT"):
                self.run("read_measurements", code)
            if all(self.read[c] for c in ("HEIGHT", "WEIGHT")):
                h, w = [self.read[c][0] for c in ("HEIGHT", "WEIGHT")]
                value = float(w["value"]) / (float(h["value"]) / 100) ** 2
                self.math.append(f"按 {h['date']} 身高和 {w['date']} 体重计算，BMI 为 {value:.1f}。")
                self.step("本地 · 计算 BMI")
        mode, answer = self.answer()
        return dict(
            mode=mode,
            answer=answer,
            trace=self.trace,
            facts=self.facts,
            references=self.refs,
            charts=self.charts,
            followup=followup(self.refs),
        )

    def remember_support(self, refs):
        # 两次草稿可能覆盖不同证据，保留有支持关系的实际材料，按首次检索顺序展示。
        def key(ref):
            return ref.get("url"), ref["question"], ref["answer"]

        accepted = {key(ref): ref for ref in self.supported_candidates + refs}
        self.supported_candidates = [accepted[key(r)] for r in self.refs if key(r) in accepted]

    def answer(self):
        t = self.topic
        if not self.model and qa.progress_only(self.q) and not self.chart_request:
            return "计划进展", qa.local_reply(self.q, self.facts, [])
        if self.limit or qa.FIT.search(t) and qa.LIMIT.search(t + "".join(self.facts)):
            return "活动限制核对", qa.local_reply(t + " 运动受限", self.facts, self.refs)
        if qa.BREATH.search(t) and re.search("憋醒|呼吸暂停|呼吸停顿|喘醒", t):
            return (
                "睡眠呼吸核对",
                "睡眠中出现憋醒或呼吸停顿，请尽快就医评估。若当前呼吸困难，请立即联系急救。",
            )
        if (
            self.math
            and not (self.model and self.refs)
            and (not self.plan_draft if self.model else not qa.PLAN.search(self.q))
            and (self.compare and self.direct or self.chart_request or "BMI" in self.direct)
            and (self.model or not qa.ADJUST.search(self.q))
        ):
            lines = list(self.math)
            lines.extend(f for f in self.facts if f.startswith("行动计划"))
            if self.refs and re.search("意思|含义|反映|为什么|科普|多久|解释|代表", self.q):
                lines.append(self.refs[0]["answer"])
            if self.charts:
                lines.append("各单位分开统计，同日先取平均。缺少记录的日期不按零计算。")
            return "记录分析", "\n".join(lines)
        if (
            (self.chart_request or self.direct and self.compare)
            and not self.codes
            and "records" not in self.scope
        ):
            return (
                "需要记录",
                "当前对话没有使用测量档案。直接发来两次带单位的数值，或开启私人助手、仅本机模式后再问。",
            )
        if (
            self.codes
            and not any(self.read.values())
            and (self.chart_request or self.direct and self.compare)
        ):
            return "需要记录", "没有查到可比较的记录。请补充相同项目、相同单位的两次记录和日期。"
        if not self.model and OLD.search(self.q) and not self.direct and not qa.ADJUST.search(self.q):
            past = [x for x in self.facts if x.startswith("以往咨询")]
            if past:
                return "以往咨询", "上次留下的线索是：\n" + "\n".join(past) + "\n这次和当时有什么变化？"
            if qa.PAST.search(self.q):
                return "以往咨询", "没有找到可用的相关咨询记录。可以补充上次的主要问题。"
        # 急症和伤口处理依照核对好的原文摘要展示，避免生成时遗漏警示。
        specific = [x for x in PRIMARY if self.refs and self.refs[0]["url"]==x["url"]]
        if not self.model and specific and any(token in specific[0]["keywords"] for token in ("流鼻血","烫伤","割伤","中暑","荨麻疹","耳鸣","牙痛","虫咬","腹痛")):
            return "本地科普",specific[0]["answer"]+"\n"+specific[0]["followup"]
        if self.model and (self.searched or self.refs or self.facts or self.plan_draft or self.math):
            self.messages = [
                dict(
                    role="system",
                    content=medical_review.SYNTHESIS + "当前日期 " + date.today().isoformat(),
                ),
                dict(role="user", content=json.dumps(medical_review.context(self), ensure_ascii=False)),
            ]
            try:
                for attempt in range(2):
                    answer = self.call([])["content"].strip()
                    if (
                        0 < len(answer) <= 1200
                        and not qa.GUARD.search(answer)
                        and not re.search(
                            r"<think|已.{0,5}(保存|记录了|安排|提醒)|我会.{0,10}(提醒|回访|记住)", answer
                        )
                        and not unsupported_action(answer, self.refs)
                        and not unsupported_detail(answer, self.refs, self.charts)
                        and not re.search(r"(?:建议|至少|应该|目标|保证|争取).{0,15}\d+.{0,3}小时", answer)
                    ):
                        invalid = []
                        if self.searched or self.refs:
                            try:
                                invalid = medical_review.verify(self, answer)
                            except (KeyError, ValueError, TypeError):
                                invalid = ["格式"]
                        if not invalid:
                            return "私人咨询" if self.scope else "健康咨询", answer
                        self.messages.append(dict(role="assistant", content=answer))
                        self.messages.append(dict(
                            role="user",
                            content=f"删掉第 {invalid} 句中未核实的内容。只写一段自然中文，三句，不编号。仅解释与原问题有关的核心结论和局限。候选不相关时，不引用它们，只用低风险、无具体数字的生理学常识简短解释。"
                        ))
                    else:
                        self.messages[0]["content"] += "\n严格控制在3句内。不写编号、药物、频次、数字、建议和操作承诺，聚焦问题本身。"
                    if attempt or self.end - time.monotonic() < 5:
                        break
                    self.step("核对建议与资料，重新组织回答")
                self.step("未通过逐句核对，已隐藏草稿")
            except (qa.Stale, InvalidTag):
                raise
            except Exception:
                self.step("生成服务暂不可用，使用本地资料")
        if self.model:
            if self.supported_candidates:
                # 不拼接可能依赖上下文的草稿残句，保留通过核验的本地资料摘要及适用限制。
                local = [
                    r
                    for r in self.supported_candidates
                    if not r.get("section", "").startswith("PMID ") and not r.get("version")
                ]
                if local:
                    self.verified_refs = [
                        dict(
                            ref,
                            support=[
                                dict(claim=line, passage=line)
                                for line in medical_review.passages(ref["answer"])
                            ],
                        )
                        for ref in local[:4]
                    ]
                    self.step("仅展示已核对到的本地资料摘要")
                    return "资料摘要", "\n\n".join(ref["answer"] for ref in self.verified_refs)
                # 英文资料已通过片段核对时，单独请求可独立阅读的中文释义，再对精简证据复核。
                saved_candidates = self.supported_candidates[:]
                if (
                    any(ref.get("version") for ref in self.supported_candidates)
                    and self.end - time.monotonic() > 9
                ):
                    old = self.refs
                    try:
                        self.refs = [
                            {k: v for k, v in ref.items() if k != "support"}
                            for ref in self.supported_candidates[:2]
                        ]
                        self.messages = [
                            dict(
                                role="system",
                                content=medical_review.SYNTHESIS
                                + "只选最相关的英文证据，忠实翻译一句直接答题的完整原文。保留限定，不扩展，不给操作建议。",
                            ),
                            dict(
                                role="user",
                                content=json.dumps(medical_review.context(self), ensure_ascii=False),
                            ),
                        ]
                        answer = self.call([])["content"].strip()
                        if (
                            0 < len(answer) <= 250
                            and not qa.GUARD.search(answer)
                            and not unsupported_action(answer, self.refs)
                            and not re.search(
                                r"<think|已.{0,5}(保存|记录了|安排|提醒)|我会.{0,10}(提醒|回访|记住)", answer
                            )
                            and not unsupported_detail(answer, self.refs, self.charts)
                            and not medical_review.verify(self, answer)
                            and self.verified_refs
                        ):
                            return "资料摘要", answer
                    except (qa.Stale, InvalidTag):
                        raise
                    except Exception:
                        self.check()
                    finally:
                        self.refs = old
                        self.supported_candidates = saved_candidates
                # 不能核实完整译文时，只展示核验选中的英文证据，避免断章拼接草稿。
                original = self.supported_candidates[0]
                excerpts = list(dict.fromkeys(item["passage"] for item in original["support"]))
                ref = {k: v for k, v in original.items() if k != "support"}
                self.verified_refs = [ref]
                if self.plan_draft:
                    self.step("核对到英文依据，原文见参考资料")
                    return "核对计划","已列出待确认的行动草案。完整解释未通过核对，参考资料保留了原文，确认前不会保存计划。"
                self.step("仅展示已核对的英文摘要片段")
                return "文献片段", (
                    "完整回答未通过核对。以下是本轮读到的相关英文摘要片段，可展开来源查看上下文。\n"
                    + "\n".join(excerpts[:2])
                )
            if self.plan_draft:
                return "核对计划", "行动草案已列在下方。请核对是否符合你的安排，确认后才会保存。"
            if self.searched or self.refs:
                return "资料不足", "这次没能核实回答中的关键说法，已隐藏未核实的内容。可以稍后重试。"
            if self.math or self.facts:
                return "资料核对", "\n".join(self.math + self.facts)
            return "资料不足", "没有取得可核实的相关资料。请补充具体情况或换个角度提问。"
        if DROWSY.search(t) and self.facts and not qa.BREATH.search(t):
            lines = []
            sleep = [ch for ch in self.charts if ch["name"] == CATALOG["SLEEP"][0]]
            if sleep:
                stat = sleep[0]["series"][0]["recent"]
                if stat["count"] == 1:
                    lines.append(
                        f"近七天只记了一晚，睡了 {stat['average']:g} 小时。单凭这一晚还看不出规律。"
                    )
                elif stat["count"]:
                    lines.append(f"近七天有 {stat['count']} 天的记录，平均睡了 {stat['average']:g} 小时。")
            habits = [
                line.split("）", 1)[-1].rstrip("。") for line in self.facts if line.startswith("日常习惯")
            ]
            if habits:
                lines.append("你提到过“" + "”“".join(habits[:2]) + "”。")
            lines.append("可以先对照前一晚的作息和第二天最困的时段，看看休息充分时是否也会打瞌睡。")
            lines.append("困倦时避免驾驶。如果经常在白天睡着，或已经影响上课和工作，请尽快就医评估。")
            lines.append("你是觉得疲倦，还是会不由自主地睡着？")
            return "本地回顾", "\n".join(lines)
        return "本地回顾", qa.local_reply(t, self.facts, self.refs)
