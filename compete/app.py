"""
医疗AI助手后端服务
使用兼容工具调用的对话模型实现智能预问诊、医学问答、病历解读、用药建议
支持RAG检索增强生成
"""
import os
import re
import json
import time
import uuid
from datetime import datetime
from functools import lru_cache, partial
from model_stream import consume
from answer_review import DRAFT_RULE, answer_parts, compare_statement, is_statement, review_answer, separate_questions
from flask import Flask, request, jsonify, render_template, Response, stream_with_context
import requests
from flask import g, has_request_context
import connections

from health_agent import AgentError, run_agent
from evidence import INSUFFICIENT, as_reference, constraints, detail_required, urgent_notice, verify_citations
from personal import personal, page as personal_page
from profiles import profiles, sessions, session_meta, medication_plans

# 默认模型从服务端环境读取，网页可单独配置当前会话。可选组件按需加载，避免首次启动就下载模型。
API_KEY = os.getenv("LLM_API_KEY", "").strip()
BASE_URL = os.getenv("LLM_BASE_URL", "").strip().rstrip("/")
MODEL_ID = os.getenv("LLM_MODEL", "qwen4-max").strip()
RAG_ENABLED = os.getenv("ENABLE_RAG", "public") != "0"
LOCAL_OCR_ENABLED = os.getenv("ENABLE_OCR", "0") == "1"
# 核验只复用现有模型服务，不会将材料发送给新服务商。
REVIEW_ENABLED = os.getenv("EVIDENCE_REVIEW", "auto").strip().lower() != "off"

if RAG_ENABLED:
    from rag_service import get_rag_service, build_rag_prompt, search_knowledge_base
    from medical_index import medical_index
    import literature

if LOCAL_OCR_ENABLED and os.getenv("OCR_ENGINE", "").lower() == "rapidocr":
    from rapid_service import RapidService
    _ocr = RapidService()
    local_ocr_image = _ocr.recognize_from_bytes

    def get_local_ocr_service():
        return _ocr
elif LOCAL_OCR_ENABLED:
    from paddle_ocr_service import get_local_ocr_service, ocr_image as local_ocr_image

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=10 * 1024 * 1024,
                  HEALTH_DB=os.getenv("HEALTH_DB", os.path.join(app.root_path, "data", "records.sqlite3")))
app.config["CHAT_OCR"] = local_ocr_image if LOCAL_OCR_ENABLED else None
app.register_blueprint(profiles)
app.register_blueprint(personal)
app.add_url_rule("/personal", "personal", personal_page)

def default_model():
    return connections.Model(BASE_URL, MODEL_ID, API_KEY)


def active_model():
    if has_request_context() and getattr(g, "client", None) and g.client.connection:
        return g.client.connection
    return default_model()


def model_post(*args, **kwargs):
    if has_request_context() and getattr(g, "client", None) and g.client.connection:
        with requests.Session() as http:
            http.trust_env = False
            return http.post(*args, **kwargs)
    return requests.post(*args, **kwargs)


@app.route("/api/connection", methods=["GET", "POST"])
def connection():
    return connections.manage(default_model())


app.config["PERSONAL_MODEL"] = lambda: partial(agent_completion, require_tools=True) if active_model().url and active_model().name else None
app.config["MODEL_LOCATION"] = BASE_URL
app.config["PERSONAL_SEARCH"] = lambda: medical_index.search if RAG_ENABLED else None


@app.before_request
def local_only():
    from companion import preferences
    if request.method == "POST" and request.path in {
        "/api/chat", "/api/chat/stream", "/api/triage", "/api/qa", "/api/report",
        "/api/medicine", "/api/imaging", "/api/hospital", "/api/health",
        "/api/medication/query", "/api/medicine/search", "/api/medication/missed-dose",
    } and preferences()["mode"] == "local":
        return jsonify(success=False, error="仅本机模式已禁用联网专项咨询，请在首页使用本地助手。"), 403


MAX_HISTORY_PER_SESSION = 20
MAX_TOKENS_PER_SESSION = 8000
SESSION_EXPIRE_SECONDS = 3600


SYSTEM_PROMPTS = {
    "triage": """你是一位专业的医疗AI助手，负责智能预问诊和导诊。请根据用户描述的症状进行分析，并给出以下建议：
1. 可能涉及的疾病类型
2. 建议挂号的科室
3. 需要立即就医还是可暂缓
4. 初步的自我护理建议

注意：你不能替代医生的诊断，仅提供参考建议。请始终提醒用户咨询专业医生。""",

    "qa": """你是一位专业的医学知识问答助手。请用通俗易懂的语言回答用户的医学问题。
要求：
1. 回答准确、专业
2. 语言通俗易懂，避免过多专业术语
3. 如果问题涉及诊断用药，请提醒用户咨询专业医生
4. 提供可靠的健康科普信息""",

    "report": """你是一位专业的医疗报告解读助手。请帮助用户解读检查报告。
要求：
1. 解释各项指标的含义
2. 指出指标是否在正常范围内
3. 如有异常，说明可能的意义
4. 提醒用户咨询医生进行专业解读
5. 不要做出诊断，仅提供参考信息""",

    "medicine": """你是一位专业的用药指导助手。请为用户提供用药指导。
要求：
1. 解释药物的用途和用法
2. 说明注意事项和副作用
3. 提醒遵医嘱用药的重要性
4. 如涉及具体用药建议，必须强调咨询医生
5. 不提供处方建议""",

    "imaging": """你是一位专业的医学影像辅助分析助手。请根据用户描述的影像检查结果进行分析。
要求：
1. 分析影像检查报告中描述的异常发现
2. 说明可能提示的疾病方向
3. 强调影像学只是辅助诊断，不能替代临床综合判断
4. 提醒用户咨询专业医生进行详细解读
5. 如涉及CT、MRI、X光等影像，仅提供参考信息""",

    "hospital": """你是一位医院信息咨询助手。请为用户提供医院科室导航和挂号指引。
要求：
1. 根据症状推荐适合就诊的科室
2. 提供挂号建议和就诊流程指导
3. 如情况紧急，建议就近急诊
4. 告知用户准备相关检查资料
5. 提供就医前的准备工作建议""",

    "health": """你是一位专业的健康管理顾问。请根据用户提供的个人信息和生活习惯，生成个性化的健康报告。
要求：
1. 根据身高体重计算BMI，评估体重状态
2. 分析生活习惯对健康的影响
3. 提供针对性的健康建议
4. 提醒定期体检的重要性
5. 用通俗易懂的语言表达，避免过度专业术语"""
}


def clean_think_tags(text):
    cleaned = re.sub(r"<think\b[^>]*>.*?(?:</think\s*>|$)", "", text, flags=re.I | re.S).strip()
    if not cleaned or re.search(r"<tool_call\b|<function=", cleaned, re.I):
        raise ValueError("模型未返回可用文本")
    return cleaned


def service_error():
    if not active_model().url or not active_model().name:
        return "请先在服务端配置 LLM_BASE_URL 和 LLM_MODEL"
    return "请求处理失败，请检查服务配置和网络连接"


def call_deepseek_api(messages, stream=False):
    model = active_model()
    if not model.url or not model.name:
        raise RuntimeError("模型服务尚未配置")
    headers = {
        "Content-Type": "application/json"
    }

    if model.key:
        headers["Authorization"] = f"Bearer {model.key}"

    data = {
        "model": model.name,
        "messages": messages,
        "temperature": 0.1 if DRAFT_RULE in messages[0]["content"] else 0.7,
        "max_tokens": 2048,
        "stream": stream
    }

    if model.name.lower().startswith("qwen"):
        data["enable_thinking"] = False
    if stream:
        return model_post(
            f"{model.url}/chat/completions",
            headers=headers,
            json=data,
            timeout=120, allow_redirects=False,
            stream=True
        )
    else:
        response = model_post(
            f"{model.url}/chat/completions",
            headers=headers,
            json=data,
            timeout=120, allow_redirects=False
        )
        if response.status_code == 200:
            result = response.json()
            choices = result.get('choices', [])
            if len(choices) == 0:
                raise Exception("API返回空响应，没有可用的结果")
            if choices[0].get("finish_reason") not in (None, "stop"):
                raise RuntimeError("回复未完成")
            raw_content = choices[0].get('message', {}).get('content', '')
            return clean_think_tags(raw_content)
        else:
            raise RuntimeError(f"模型请求失败，状态码 {response.status_code}")


def cleanup_expired_sessions():
    now = time.time()
    expired = [sid for sid, meta in session_meta.items()
               if now - meta.get('last_active', 0) > SESSION_EXPIRE_SECONDS]
    for sid in expired:
        sessions.pop(sid, None)
        session_meta.pop(sid, None)


def get_or_create_session(session_id, mode):
    cleanup_expired_sessions()

    if session_id not in sessions:
        sessions[session_id] = []
        session_meta[session_id] = {
            'mode': mode,
            'created_at': time.time(),
            'last_active': time.time()
        }
    else:
        session_meta[session_id]['last_active'] = time.time()

    return sessions[session_id]


def estimate_tokens(text):
    return len(text) // 2 if text else 0

def add_to_session(session_id, role, content):
    history = sessions.get(session_id, [])
    history.append({"role": role, "content": content})

    while len(history) > MAX_HISTORY_PER_SESSION:
        history.pop(0)

    total_tokens = sum(estimate_tokens(msg.get('content', '')) for msg in history)
    while total_tokens > MAX_TOKENS_PER_SESSION and len(history) > 2:
        removed = history.pop(0)
        total_tokens -= estimate_tokens(removed.get('content', ''))

    sessions[session_id] = history


def build_messages(system_prompt, history, current_message=None):
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend({"role": m["role"], "content": m["content"]} for m in history)
    if current_message:
        # 历史已含本轮原问题。只在发送给模型的副本中使用增强后的问题。
        messages[-1] = {"role": "user", "content": current_message}
    return messages


@app.route('/')
def index():
    return personal_page()


@app.get("/tools")
def specialist_tools():
    from flask import redirect
    return redirect("/personal")


@app.get("/records")
def record_page():
    return render_template("records.html")


@app.route('/api/health', methods=['GET'])
def health_check():
    model = active_model()
    rag_status = {}
    ocr_status = {}
    if RAG_ENABLED:
        rag_service = get_rag_service()
        rag_status = rag_service.get_status()

    if LOCAL_OCR_ENABLED:
        ocr_svc = get_local_ocr_service()
        ocr_status = ocr_svc.get_status()

    return jsonify({
        "success": True,
        "status": "healthy",
        "model": model.name,
        "model_configured": bool(model.url and model.name),
        "agent_mode": "agent",
        "rag_enabled": RAG_ENABLED,
        "evidence_review": "auto" if RAG_ENABLED and REVIEW_ENABLED else "off",
        "rag_status": rag_status,
        "personal_rag": dict(medical_index.get_status(), literature=literature.enabled(),
                             medical_terms=len(literature.vocabulary())) if RAG_ENABLED else {},
        "ocr_enabled": LOCAL_OCR_ENABLED,
        "ocr_status": ocr_status,
        "timestamp": datetime.now().isoformat()
    })


def sse(payload):
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def agent_completion(messages, tools, timeout, stream=False, require_tools=False):
    model = active_model()
    headers = {"Authorization": f"Bearer {model.key}"} if model.key else {}
    payload = {"model": model.name, "messages": messages, "stream": stream, "temperature": 0.2,
               "max_tokens": 2048}
    if tools:
        payload.update(tools=tools, tool_choice="required" if require_tools else "auto")
    if model.name.lower().startswith("qwen"):
        payload["enable_thinking"] = False
    response = model_post(f"{model.url}/chat/completions", headers=headers, json=payload,
                             timeout=timeout, allow_redirects=False, stream=stream)
    if response.status_code in (400, 422):
        response.close()
        raise AgentError("模型拒绝了请求，请检查工具调用支持和上下文长度。")
    if stream and "text/event-stream" in response.headers.get("Content-Type", ""):
        return response
    response.raise_for_status()
    data = response.json()
    if require_tools and has_request_context():
        usage = getattr(g, "model_usage", {"calls": 0, "tokens": 0})
        usage["calls"] += 1
        usage["tokens"] += int((data.get("usage") or {}).get("total_tokens") or 0)
        g.model_usage = usage
    choice = data["choices"][0]
    if choice.get("finish_reason") not in (None, "stop", "tool_calls"):
        raise AgentError("模型输出未完成，请缩短问题后重试。")
    return choice["message"]


def review_completion(messages, timeout):
    model = active_model()
    if not model.url or not model.name:
        raise ValueError("尚未配置模型服务")
    payload = dict(model=model.name, messages=messages, temperature=0, stream=False, max_tokens=512)
    if model.name.lower().startswith("qwen"):
        payload.update(enable_thinking=False, response_format={"type": "json_object"})
    headers = {"Authorization": f"Bearer {model.key}"} if model.key else {}
    with model_post(f"{model.url}/chat/completions", headers=headers, json=payload,
                       timeout=timeout, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("复核请求失败")
        choice = response.json()["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise ValueError("复核响应不完整")
        return choice["message"]["content"]


def agent_chat(data, stream=False):
    message = data.get("message")
    sid = data.get("session_id") or str(uuid.uuid4())
    if (not isinstance(message, str) or not 1 <= len(message.strip()) <= 6000
            or not isinstance(sid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", sid)):
        return jsonify(success=False, error="请输入 1 至 6000 字的问题和有效会话编号。"), 400
    cleanup_expired_sessions()
    meta = session_meta.get(sid)
    if meta and meta["mode"] != "agent":
        return jsonify(success=False, error="请为智能体开启独立会话。"), 409
    history = get_or_create_session(sid, "agent")
    message = message.strip()

    fixed = urgent_notice(message)
    checked = (RAG_ENABLED and data.get("use_rag", True) is True
               and (constraints(message) or (REVIEW_ENABLED and detail_required(message))))
    if not fixed and checked and not search_knowledge_base(message, top_k=3):
        fixed = INSUFFICIENT
    if not fixed and (not active_model().url or not active_model().name):
        return jsonify(success=False, error=service_error()), 503

    def events():
        steps = []
        try:
            search = None
            if RAG_ENABLED and data.get("use_rag", True) is True and get_rag_service().is_ready:
                search = search_knowledge_base
            model = partial(agent_completion, stream=True) if stream else agent_completion
            review = review_completion if REVIEW_ENABLED and search else None
            iterator = run_agent(list(history), message, model, search, review) if not fixed else [
                {"response": fixed, "evidence": "insufficient" if fixed == INSUFFICIENT else "urgent",
                 "draft": None, "references": [], "published": ""}
            ]
            for event in iterator:
                if "content" in event:
                    yield event
                    continue
                if "step" in event:
                    steps.append(event["step"])
                    yield event
                    continue
                if sessions.get(sid) is not history:
                    raise AgentError("会话已被清空或修改，请重新提问。")
                add_to_session(sid, "user", message)
                add_to_session(sid, "assistant", event["response"])
                history[-1].update(steps=steps, draft=event["draft"], references=event["references"],
                                   evidence=event["evidence"], review=event.get("review", {}))
                if not stream:
                    event.pop("published", None)
                yield {"success": True, "mode": "agent", "session_id": sid,
                       "steps": steps, **event}
        except AgentError as exc:
            yield {"success": False, "error": str(exc)}
        except (requests.Timeout, TimeoutError):
            yield {"success": False, "error": "模型响应超时，请稍后重试。"}
        except Exception:
            yield {"success": False, "error": service_error()}

    if not stream:
        result = next(event for event in events() if "step" not in event)
        return jsonify(result), 200 if result["success"] else 502

    def generate():
        for event in events():
            if "response" in event:
                if event["published"].strip() != event["response"]:
                    yield sse({"content": event["response"], "replace": bool(event["published"])})
                event = {"done": True, "session_id": sid, "draft": event["draft"],
                         "references": event["references"], "evidence": event["evidence"],
                         "review": event.get("review", {})}
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@lru_cache(maxsize=1)
def public_answers():
    """快捷回答只认内置资料的完整标题与原文，不能被自建索引的同名条目替换。"""
    from rag_store import PUBLIC, load_docs
    return {doc["question"].rstrip("？?"): as_reference(doc) for doc in load_docs(PUBLIC)}


def _evidence_result(text, refs, retrieved):
    checked, status = verify_citations(text, refs)
    if retrieved and not refs and status != "invalid":
        status = "insufficient"
    return checked, status


def _chat(data, stream=False, fixed_mode=None):
    if not isinstance(data, dict) or not data:
        return jsonify(success=False, error="请求体不能为空"), 400
    mode = fixed_mode or data.get("mode", "qa")
    if mode == "agent":
        return agent_chat(data, stream)
    field = {"qa": "question", "triage": "symptoms"}.get(fixed_mode, "message")
    raw = data.get(field)
    sid = data.get("session_id") or str(uuid.uuid4())
    if (not isinstance(mode, str) or mode not in SYSTEM_PROMPTS or not isinstance(raw, str)
            or not 1 <= len(raw.strip()) <= 12000 or not isinstance(sid, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", sid)):
        return jsonify(success=False, error="请核对模式、问题和会话编号"), 400
    message = raw.strip()
    history = get_or_create_session(sid, mode)
    if session_meta[sid]["mode"] != mode:
        return jsonify(success=False, error="请切换到独立会话"), 409
    fixed = urgent_notice(message)
    retrieved = not fixed and RAG_ENABLED and data.get("use_rag", True) is True and get_rag_service().is_ready
    direct = (public_answers().get(message.rstrip("？?"))
              if REVIEW_ENABLED and retrieved and mode == "qa" and not history
              and get_rag_service().builtin_only and get_rag_service().documents is None else None)
    if direct:
        enhanced, hits = message, [direct]
        fixed = direct["answer"] + " [1]"
    else:
        enhanced, hits = build_rag_prompt(message, mode) if retrieved else (message, [])
    refs = [as_reference(hit) for hit in hits]
    # 本轮获得回复后再提交历史，避免失败、断流或取消留下孤立问题。
    messages = build_messages(SYSTEM_PROMPTS[mode], history + [{"role": "user", "content": message}], enhanced)
    reviewing = bool(REVIEW_ENABLED and mode == "qa" and refs and not fixed)
    comparing = reviewing and not history and is_statement(message)
    questions = separate_questions(message) if reviewing and not history and not comparing else []
    if reviewing:
        messages[0]["content"] += "\n" + DRAFT_RULE
    if not fixed and retrieved and not refs and mode == "qa" and (constraints(message) or REVIEW_ENABLED):
        fixed = INSUFFICIENT
    if fixed and not direct:
        refs = []
        hits = []
    if retrieved and not refs:
        messages[0]["content"] += "\n本轮未找到直接资料。请说明局限，不要伪造引用。"

    review = {}

    def save(text):
        if sessions.get(sid) is not history:
            raise ValueError("会话已被清空或编辑")
        if questions:
            checked, status, info = answer_parts(questions, refs, review_completion)
            review.update(info)
        elif comparing:
            checked, status, info = compare_statement(message, refs, review_completion)
            review.update(info)
        else:
            checked, status = _evidence_result(clean_think_tags(text), refs, retrieved)
            if reviewing and status != "invalid":
                checked, status, info = review_answer(message, checked, refs, review_completion)
                review.update(info)
        if sessions.get(sid) is not history:
            raise ValueError("会话已被清空或编辑")
        if direct:
            status = "excerpt"
        elif fixed and fixed != INSUFFICIENT:
            status = "urgent"
        add_to_session(sid, "user", message)
        add_to_session(sid, "assistant", checked)
        history[-1].update(references=refs, evidence=status, review=review)
        return checked, status

    if not stream:
        try:
            result, status = save(None if comparing or questions else fixed or call_deepseek_api(messages))
            extra = dict(references=refs, rag_sources=hits, rag_used=True) if refs else {}
            return jsonify(success=True, response=result, mode=mode, session_id=sid, evidence=status, review=review, **extra)
        except Exception:
            return jsonify(success=False, error=service_error()), 500

    def generate():
        try:
            published = ""
            if comparing or questions:
                yield sse({"progress": "正在逐项对照资料原文…"})
                text = None
            elif fixed:
                text = fixed
            else:
                if reviewing:
                    yield sse({"progress": "正在核对本轮资料，核验后显示回答…"})
                parts = consume(call_deepseek_api(messages, stream=True), refs, publish=not reviewing)
                try:
                    while True:
                        yield sse(next(parts))
                except StopIteration as done:
                    if done.value.get("tool_calls"):
                        raise RuntimeError("普通问答未启用工具")
                    text = done.value["content"].strip()
                    published = done.value["published"]
                finally:
                    parts.close()
            if not text and not (comparing or questions):
                raise RuntimeError("模型返回空结果")
            text, status = save(text)
            if published.strip() != text:
                yield sse({"content": text, "replace": bool(published)})
            yield sse({"done": True, "session_id": sid, "references": refs, "evidence": status, "review": review})
        except Exception:
            yield sse({"error": service_error()})

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.post("/api/chat")
def chat():
    return _chat(request.get_json())


@app.post("/api/chat/stream")
def chat_stream():
    return _chat(request.get_json(), stream=True)


@app.post("/api/triage")
def triage():
    return _chat(request.get_json(), fixed_mode="triage")


@app.post("/api/qa")
def qa():
    return _chat(request.get_json(), fixed_mode="qa")


@app.route('/api/report', methods=['POST'])
def report():
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    report_content = data.get('report', '').strip()
    if not report_content:
        return jsonify({"success": False, "error": "报告内容不能为空"}), 400

    session_id = data.get('session_id') or str(uuid.uuid4())
    history = get_or_create_session(session_id, 'report')

    user_input = f"请解读以下检查报告：\n{report_content}"
    add_to_session(session_id, "user", user_input)

    messages = build_messages(SYSTEM_PROMPTS['report'], history)

    try:
        result = call_deepseek_api(messages)
        add_to_session(session_id, "assistant", result)

        return jsonify({
            "success": True,
            "response": result,
            "mode": "report",
            "session_id": session_id
        })
    except Exception:
        return jsonify({"success": False, "error": service_error()}), 500


@app.route('/api/medicine', methods=['POST'])
def medicine():
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    medicine_name = data.get('medicine', '').strip()
    user_question = data.get('question', '').strip()
    if not medicine_name:
        return jsonify({"success": False, "error": "药品名称不能为空"}), 400

    session_id = data.get('session_id') or str(uuid.uuid4())
    history = get_or_create_session(session_id, 'medicine')

    user_input = f"关于药品【{medicine_name}】的问题：{user_question or '请详细介绍'}"
    add_to_session(session_id, "user", user_input)

    messages = build_messages(SYSTEM_PROMPTS['medicine'], history)

    try:
        result = call_deepseek_api(messages)
        add_to_session(session_id, "assistant", result)

        return jsonify({
            "success": True,
            "response": result,
            "mode": "medicine",
            "session_id": session_id
        })
    except Exception:
        return jsonify({"success": False, "error": service_error()}), 500


@app.route('/api/imaging', methods=['POST'])
def imaging():
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    imaging_type = data.get('type', '')
    findings = data.get('findings', '').strip()
    conclusion = data.get('conclusion', '').strip()

    if not findings:
        return jsonify({"success": False, "error": "影像描述不能为空"}), 400

    session_id = data.get('session_id') or str(uuid.uuid4())
    history = get_or_create_session(session_id, 'imaging')

    user_input = f"""影像检查类型：{imaging_type or '未说明'}
影像描述：{findings}
诊断结论：{conclusion or '未提供'}

请进行专业分析。"""
    add_to_session(session_id, "user", user_input)

    messages = build_messages(SYSTEM_PROMPTS['imaging'], history)

    try:
        result = call_deepseek_api(messages)
        add_to_session(session_id, "assistant", result)

        return jsonify({
            "success": True,
            "response": result,
            "mode": "imaging",
            "session_id": session_id
        })
    except Exception:
        return jsonify({"success": False, "error": service_error()}), 500


@app.route('/api/hospital', methods=['POST'])
def hospital():
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    symptoms = data.get('symptoms', '').strip()
    location = data.get('location', '').strip()

    if not symptoms:
        return jsonify({"success": False, "error": "症状描述不能为空"}), 400

    session_id = data.get('session_id') or str(uuid.uuid4())
    history = get_or_create_session(session_id, 'hospital')

    user_input = f"患者症状：{symptoms}，所在地区：{location or '未说明'}，请提供就诊科室建议和挂号指引"
    add_to_session(session_id, "user", user_input)

    messages = build_messages(SYSTEM_PROMPTS['hospital'], history)

    try:
        result = call_deepseek_api(messages)
        add_to_session(session_id, "assistant", result)

        return jsonify({
            "success": True,
            "response": result,
            "mode": "hospital",
            "session_id": session_id
        })
    except Exception:
        return jsonify({"success": False, "error": service_error()}), 500


@app.route('/api/health', methods=['POST'])
def health():
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    gender = data.get('gender', '').strip()
    age = data.get('age', '').strip()
    height = data.get('height', '').strip()
    weight = data.get('weight', '').strip()
    lifestyle = data.get('lifestyle', '').strip()

    if not all([gender, age, height, weight]):
        return jsonify({"success": False, "error": "性别、年龄、身高、体重为必填项"}), 400

    try:
        h = float(height) / 100
        w = float(weight)
        if h <= 0 or w <= 0:
            raise ValueError
        bmi = w / (h * h)
        if bmi < 18.5:
            bmi_status = "偏瘦"
        elif bmi < 24:
            bmi_status = "正常"
        elif bmi < 28:
            bmi_status = "偏胖"
        else:
            bmi_status = "肥胖"
    except (ValueError, ZeroDivisionError):
        bmi = 0
        bmi_status = "无法计算"

    session_id = data.get('session_id') or str(uuid.uuid4())
    history = get_or_create_session(session_id, 'health')

    user_input = f"""请根据以下信息生成健康报告：
- 性别：{gender}
- 年龄：{age}岁
- 身高：{height}cm
- 体重：{weight}kg
- BMI：{bmi:.1f}（{bmi_status}）
- 生活习惯：{lifestyle or '未说明'}

请提供详细的健康分析和建议。"""
    add_to_session(session_id, "user", user_input)

    messages = build_messages(SYSTEM_PROMPTS['health'], history)

    try:
        result = call_deepseek_api(messages)
        add_to_session(session_id, "assistant", result)

        return jsonify({
            "success": True,
            "response": result,
            "mode": "health",
            "session_id": session_id,
            "bmi": round(bmi, 1) if bmi else 0,
            "bmi_status": bmi_status
        })
    except Exception:
        return jsonify({"success": False, "error": service_error()}), 500


@app.route('/api/rag/search', methods=['POST'])
def rag_search():
    """RAG知识库检索接口"""
    if not RAG_ENABLED:
        return jsonify({
            "success": False,
            "error": "RAG服务未启用"
        }), 503

    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    if not isinstance(data, dict) or not isinstance(data.get("query"), str):
        return jsonify(success=False, error="请提供文本查询"), 400
    query = data["query"].strip()
    top_k = data.get('top_k', 5)
    if len(query) > 2000 or type(top_k) is not int or not 1 <= top_k <= 10:
        return jsonify(success=False, error="查询限 2000 字，top_k 为 1 至 10 的整数"), 400

    if not query:
        return jsonify({"success": False, "error": "查询内容不能为空"}), 400

    rag_service = get_rag_service()

    if not rag_service.is_ready:
        return jsonify({
            "success": False,
            "error": "RAG索引未构建，请先运行 build_vector_index.py"
        }), 503

    try:
        results = search_knowledge_base(query, top_k)
        return jsonify({
            "success": True,
            "query": query,
            "results": results,
            "total": len(results),
            "evidence": "candidates" if results else "insufficient"
        })
    except Exception:
        return jsonify(success=False, error="知识库检索失败，请检查本地索引。"), 500


@app.route('/api/rag/status', methods=['GET'])
def rag_status():
    """获取RAG服务状态"""
    if not RAG_ENABLED:
        return jsonify({
            "success": True,
            "rag_enabled": False,
            "message": "RAG服务未启用"
        })

    rag_service = get_rag_service()
    status = rag_service.get_status()

    return jsonify({
        "success": True,
        "rag_enabled": True,
        **status
    })


@app.route('/api/history', methods=['GET'])
def get_history():
    session_id = request.args.get('session_id', '')
    cleanup_expired_sessions()
    if not session_id or session_id not in sessions:
        return jsonify({
            "success": True,
            "history": [],
            "session_id": session_id
        })
    return jsonify({
        "success": True,
        "history": sessions[session_id],
        "session_id": session_id
    })


@app.route('/api/clear', methods=['POST'])
def clear_session():
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    session_id = data.get('session_id', '')
    if session_id and session_id in sessions:
        sessions.pop(session_id, None)
        session_meta.pop(session_id, None)

    return jsonify({
        "success": True,
        "message": "会话已清除"
    })


@app.route('/api/message/edit', methods=['POST'])
def edit_message():
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    session_id = data.get('session_id', '')
    message_index = data.get('index', -1)

    if not session_id or session_id not in sessions:
        return jsonify({"success": False, "error": "会话不存在"}), 404

    history = sessions[session_id]
    if message_index < 0 or message_index >= len(history):
        return jsonify({"success": False, "error": "消息索引无效"}), 400

    removed_messages = history[message_index:]
    sessions[session_id] = history[:message_index]

    user_message = None
    for msg in removed_messages:
        if msg.get('role') == 'user':
            user_message = msg.get('content', '')
            break

    return jsonify({
        "success": True,
        "removed_count": len(removed_messages),
        "user_message": user_message,
        "remaining_history": sessions[session_id]
    })


@app.route('/api/ocr', methods=['POST'])
def ocr_image_api():
    """使用已启用的服务端 OCR 引擎识别报告图片。"""
    if request.content_length and request.content_length > app.config["MAX_CONTENT_LENGTH"]:
        return jsonify(success=False, error="图片请求过大，请先裁剪"), 413
    try:
        if 'image' not in request.files:
            return jsonify({"success": False, "error": "未上传图片"}), 400

        image_file = request.files['image']
        if image_file.filename == '':
            return jsonify({"success": False, "error": "未选择图片"}), 400

        image_bytes = image_file.read()

        if not LOCAL_OCR_ENABLED:
            return jsonify({
                "success": False,
                "error": "本地 OCR 未启用，请安装对应识别依赖，并配置 ENABLE_OCR 和 OCR_ENGINE"
            }), 503

        if request.form.get("purpose") == "report" and os.getenv("OCR_ENGINE") == "rapidocr":
            result = local_ocr_image(image_bytes, report=True)
        else:
            result = local_ocr_image(image_bytes)

        if result.get('success'):
            return jsonify({
                "success": True,
                "text": result['text'],
                "original": result.get("original",result["text"]),
                "retried": result.get("retried",0),
                "engine": result.get('engine', 'PaddleOCR'),
                "confidence": result.get('confidence', 0),
                "line_count": result.get('line_count', 0),
                "line_confidence": result.get("line_confidence", [])
            })
        else:
            return jsonify(result), 500

    except Exception:
        return jsonify({"success": False, "error": "图片识别失败"}), 500


# 用药计划在每个客户端的独立会话内保存。


@app.route('/api/medication/plans', methods=['GET'])
def get_medication_plans():
    """获取用药计划列表"""
    user_id = request.args.get('user_id', 'default')
    plans = medication_plans.get(user_id, [])
    return jsonify({
        "success": True,
        "plans": plans
    })


@app.route('/api/medication/plans', methods=['POST'])
def save_medication_plan():
    """保存用药计划"""
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    user_id = data.get('user_id', 'default')
    plan = data.get('plan', {})

    if not plan.get('name'):
        return jsonify({"success": False, "error": "药品名称不能为空"}), 400

    # 生成计划ID
    plan_id = str(uuid.uuid4())
    plan['id'] = plan_id
    plan['created_at'] = datetime.now().isoformat()

    if user_id not in medication_plans:
        medication_plans[user_id] = []

    medication_plans[user_id].append(plan)

    return jsonify({
        "success": True,
        "plan": plan,
        "message": "用药计划已保存"
    })


@app.route('/api/medication/plans/<plan_id>', methods=['DELETE'])
def delete_medication_plan(plan_id):
    """删除用药计划"""
    user_id = request.args.get('user_id', 'default')

    if user_id in medication_plans:
        medication_plans[user_id] = [
            p for p in medication_plans[user_id] if p.get('id') != plan_id
        ]

    return jsonify({
        "success": True,
        "message": "用药计划已删除"
    })


@app.route('/api/medication/query', methods=['POST'])
def query_medication():
    """查询药物信息"""
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    medicine_name = data.get('name', '').strip()
    if not medicine_name:
        return jsonify({"success": False, "error": "药品名称不能为空"}), 400

    # 构建查询消息
    query_message = f"""请详细介绍药品【{medicine_name}】，包括以下内容：

1. 药品简介和适应症
2. 用法用量
3. 不良反应和副作用
4. 禁忌症和注意事项
5. 药物相互作用
6. 储存条件

请用通俗易懂的语言解答，并提醒患者遵医嘱用药。"""

    # 调用AI获取药物信息
    messages = [
        {"role": "system", "content": SYSTEM_PROMPTS['medicine']},
        {"role": "user", "content": query_message}
    ]

    try:
        result = call_deepseek_api(messages)
        return jsonify({
            "success": True,
            "name": medicine_name,
            "info": result
        })
    except Exception:
        return jsonify({
            "success": False,
            "error": service_error()
        }), 500


@app.route('/api/medicine/search', methods=['POST'])
def search_medicine():
    """搜索药品信息 - 返回结构化数据"""
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    keyword = data.get('keyword', '').strip()
    if not keyword:
        return jsonify({"success": False, "error": "请输入药品名称"}), 400

    # 构建查询消息
    query_message = f"""请提供药品【{keyword}】的详细信息，严格按照以下JSON格式返回：

{{
    "name": "药品名称",
    "introduction": "药品简介（2-3句话）",
    "indication": "适应症（列出主要用途）",
    "dosage": "用法用量（常规剂量，具体遵医嘱）",
    "sideEffects": "不良反应和副作用",
    "contraindications": "禁忌症（哪些人不能使用）",
    "precautions": "注意事项"
}}

请确保返回的是有效的JSON格式，不要添加其他文字说明。所有内容用通俗易懂的语言描述。"""

    messages = [
        {"role": "system", "content": "你是一位专业的药学知识助手。请严格按照要求的JSON格式返回药品信息，不要添加任何额外文字。"},
        {"role": "user", "content": query_message}
    ]

    try:
        result = call_deepseek_api(messages)

        # 尝试解析JSON
        try:
            # 提取JSON部分
            json_match = re.search(r'\{[\s\S]*\}', result)
            if json_match:
                info = json.loads(json_match.group())
            else:
                info = {
                    "name": keyword,
                    "introduction": result,
                    "indication": "请咨询医生或药师",
                    "dosage": "请遵医嘱",
                    "sideEffects": "请详见药品说明书",
                    "contraindications": "请咨询医生",
                    "precautions": "请遵医嘱用药"
                }
        except json.JSONDecodeError:
            info = {
                "name": keyword,
                "introduction": result,
                "indication": "请咨询医生或药师",
                "dosage": "请遵医嘱",
                "sideEffects": "请详见药品说明书",
                "contraindications": "请咨询医生",
                "precautions": "请遵医嘱用药"
            }

        return jsonify({
            "success": True,
            "info": info
        })
    except Exception:
        return jsonify({
            "success": False,
            "error": service_error()
        }), 500


@app.route('/api/medication/missed-dose', methods=['POST'])
def missed_dose_advice():
    """漏服处理建议"""
    data = request.get_json()
    if not data:
        return jsonify({"success": False, "error": "请求体不能为空"}), 400

    medicine_name = data.get('name', '').strip()
    missed_time = data.get('missed_time', '未说明')
    next_dose_time = data.get('next_dose_time', '未说明')

    query_message = f"""患者漏服了药品【{medicine_name}】：
- 漏服时间：{missed_time}
- 下次服药时间：{next_dose_time}

请给出漏服处理建议，包括：
1. 提醒查阅该药品说明书的漏服指引或咨询医生、药师
2. 不直接指定补服时间或剂量，提醒不要自行加倍用药
3. 注意事项
4. 什么情况下需要就医

请给出专业但通俗易懂的建议。"""

    messages = [
        {"role": "system", "content": SYSTEM_PROMPTS['medicine']},
        {"role": "user", "content": query_message}
    ]

    try:
        result = call_deepseek_api(messages)
        return jsonify({
            "success": True,
            "advice": result
        })
    except Exception:
        return jsonify({
            "success": False,
            "error": service_error()
        }), 500


if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"

    print("=" * 50)
    print("🏥 医疗AI助手服务启动中...")
    print(f"📡 访问地址: http://127.0.0.1:{port}")

    if RAG_ENABLED:
        rag_service = get_rag_service()
        rag_status = rag_service.get_status()
        if rag_status.get('is_ready'):
            print(f"📚 RAG服务: 已启用 (文档数: {rag_status.get('document_count', 0):,})")
            print(f"   索引类型: {rag_status.get('index_type', 'FlatIP')}")
        else:
            print("📚 RAG服务: 已加载但索引未构建")
            print("   请运行: python build_vector_index.py")
    else:
        print("📚 RAG服务: 未启用")

    if LOCAL_OCR_ENABLED:
        ocr_svc = get_local_ocr_service()
        ocr_status = ocr_svc.get_status()
        if ocr_status.get('is_ready'):
            print(f"🔍 本地OCR: 已启用 ({ocr_status.get('engine', 'PaddleOCR')}, {ocr_status.get('lang', '中英文')})")
        else:
            print("⚠️  本地OCR: 加载失败")
    else:
        print("🔍 本地OCR: 未启用")

    print("=" * 50)

    if not debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        import clock_reminders
        clock_reminders.start(app)
    app.run(debug=debug, host=os.getenv("HOST", "127.0.0.1"), port=port)
