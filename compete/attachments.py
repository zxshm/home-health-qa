"""只在本机解析附件。对话和资料检索只使用限定字段，原件单独加密。"""

import hashlib
import hmac
import io
import json
import re
import secrets
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from flask import current_app, g
import advisor
import drug_labels
import profiles
from medical_terms import CATALOG, find_indicators
from measurements import report_drafts, validate_record, sampling_conditions

IDENTITY = re.compile(
    r"姓名|身份证|住院号|病历号|门诊号|患者名|出生日期|联系电话|手机号|证件号|住址|患者[:：]|patient\s*(name|id|:)|\d{10,}|@",
    re.I,
)
DATE = re.compile(
    r"(?:检测|检验|检查|报告|采样|采集|体检|送检|测量)(?:时间|日期)?[\s:：]*(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})(?!\d)"
)
IMAGE = {".jpg", ".jpeg", ".webp", ".png"}
DEFAULT_QUESTION = "请解读这些附件，说明值得关注的地方、能和过去比较的变化以及需要核实的信息。"


def office(raw, ext):
    from defusedxml.ElementTree import fromstring

    with ZipFile(io.BytesIO(raw)) as z:
        if len(z.infolist()) > 500 or sum(e.file_size for e in z.infolist()) > 12_000_000:
            raise ValueError("解压后文件过大")

        def xml(name):
            return fromstring(z.read(name))

        def texts(node):
            return "".join(t.text or "" for t in node.findall(".//{*}t"))

        if ext == ".docx":
            body = xml("word/document.xml").find("{*}body")
            for part in body:
                if part.tag.endswith("}p"):
                    yield texts(part)
                for row in part.findall(".//{*}tr"):
                    yield " ".join(texts(c) for c in row.findall("{*}tc"))
        else:
            strings = (
                [texts(s) for s in xml("xl/sharedStrings.xml")]
                if "xl/sharedStrings.xml" in z.namelist()
                else []
            )
            for name in sorted(z.namelist()):
                if not re.fullmatch(r"xl/worksheets/sheet\d+.xml", name):
                    continue
                for row in xml(name).findall(".//{*}row"):
                    values = []
                    for cell in row.findall("{*}c"):
                        if cell.find("{*}f") is not None:
                            values = []
                            break
                        value = cell.findtext("{*}v") or texts(cell)
                        values.append(strings[int(value)] if cell.get("t") == "s" else value)
                    yield " ".join(values)


def extract(raw, ext):
    confidence = []
    originals = []

    def scan(data):
        ocr = current_app.config.get("CHAT_OCR")
        if not ocr:
            raise ValueError("本机未启用图片识别，请使用文字版报告。")
        r = ocr(data, report=True)
        if not r.get("success"):
            raise ValueError("没有读到文字，请裁剪清晰的报告区域。")
        confidence.append(0 if r.get("retried") else min(r.get("line_confidence") or [0]))
        originals.append(r.get("original", r["text"]))
        # 单位内部形近字符只生成待核对候选，不作为可归档的测量。
        candidate = re.sub(r"(?i)\bmmo[1i]/[l1]\b", "mmol/L", r["text"])
        if candidate != r["text"]:
            confidence[-1] = 0
        return candidate

    pages = []
    if raw.startswith(b"%PDF-"):
        import fitz

        ext = ".pdf"
        with fitz.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass or len(doc) > 12:
                raise ValueError("请上传不超过 12 页的未加密 PDF。")
            for page in doc:
                words = page.get_text("words", sort=True)
                lines = []
                for x, y, _, _, word, *_ in sorted(words, key=lambda w: (w[1], w[0])):
                    if not lines or abs(y - lines[-1][0]) > 3:
                        lines.append((y, []))
                    lines[-1][1].append((x, word))
                text = "\n".join(" ".join(w for _, w in sorted(line)) for _, line in lines)
                if len(text.strip()) < 12:
                    scale = min(2.4, 2500 / max(page.rect.width, page.rect.height))
                    text = scan(page.get_pixmap(matrix=fitz.Matrix(scale, scale)).tobytes("png"))
                pages.append(text)
    elif ext in IMAGE:
        pages = [scan(raw)]
    elif ext in {".docx", ".xlsx"}:
        lines = []
        total = 0
        for line in office(raw, ext):
            total += len(line) + 1
            if total > 15000:
                raise ValueError("文档过长，请只上传相关部分。")
            lines.append(line)
        pages = ["\n".join(lines)]
    elif ext in {".txt", ".csv", ".md", ".tsv"}:
        text = raw.decode("utf-8-sig")
        if ext in {".csv", ".tsv"}:
            import csv

            text = "\n".join(
                " ".join(row)
                for row in csv.reader(io.StringIO(text), delimiter="," if ext == ".csv" else "\t")
            )
        pages = [text]
    else:
        raise ValueError("不支持此格式，请上传报告图片、PDF、DOCX、XLSX 或文本。")
    text = "\n".join(pages)
    if not text.strip() or len(text) > 15000 or "\x00" in text:
        raise ValueError("文档为空、含二进制内容或超过 15000 字。")
    return text, ext, confidence, "\n".join(originals) if ext in IMAGE else text


def read_files(files, emit):
    if not 1 <= len(files) <= 5:
        raise ValueError("一次可发送 1 至 5 份附件。")
    docs = []
    for pos, file in enumerate(files, 1):
        emit(f"本机解析附件 {pos}/{len(files)}")
        raw = file.read(8_000_001)
        if not raw or len(raw) > 8_000_000:
            raise ValueError("每份附件须非空且不超过 8 MB。")
        try:
            text, ext, scores, preview = extract(raw, Path(file.filename or "").suffix.lower())
        except Exception as exc:
            raise ValueError(f"附件 {pos} 读取失败。请核对格式、清晰度、页数或文件大小。") from exc
        sensitive = bool(
            IDENTITY.search(text)
            or advisor.other(text)
            or re.search(r"他人|家人|示例|模拟|样例|其他人|母亲|父亲|朋友", text)
        )
        dates = set()
        for parts in DATE.findall(text):
            try:
                dates.add(date(*map(int, parts)))
            except ValueError:
                dates.add(date.max)
        day = str(next(iter(dates))) if len(dates) == 1 and next(iter(dates)) <= date.today() else ""
        drafts = report_drafts(text)
        codes = Counter(r["code"] for r in drafts["rows"])
        rows = []
        review = bool(scores and min(scores) < 0.97 or len(sampling_conditions(text)) > 1)
        for row in drafts["rows"][:80]:
            ref = row["reference"]
            flag = "未给范围"
            if ref:
                a, b = map(Decimal, re.findall(r"\d+(?:\.\d+)?", ref))
                flag = (
                    "需核对"
                    if a >= b
                    else (
                        "偏低"
                        if Decimal(row["value"]) < a
                        else "偏高" if Decimal(row["value"]) > b else "范围内"
                    )
                )
            try:
                validate_record(dict(row, date=day or str(date.today())))
                ok = not review and flag != "需核对" and codes[row["code"]] == 1
            except ValueError:
                ok = False
            rows.append(dict(row, label=CATALOG[row["code"]][0], flag=flag, verified=ok, change=""))
        drugs = [drug_labels.NAMES[k][0] for k in sorted(drug_labels.identify(text))][:10]
        topics = list(dict.fromkeys(CATALOG[k][0] for _, _, k in find_indicators(text)))[:12]
        doc = dict(
            index=pos,
            kind="检验报告" if rows else "药品资料" if drugs else "文字资料",
            date=day,
            rows=rows,
            drugs=drugs,
            topics=topics,
            ocr=bool(scores),
            protected=sensitive,
            notice="",
            preview=preview[:4000],
            skipped=len(drafts["skipped"]) + max(0, len(drafts["rows"]) - 80),
        )
        docs.append((doc, raw, ext))
    return docs


def summarize(docs, records):
    facts = []
    for doc, _, _ in docs:
        lines = [f"附件 {doc['index']} · {doc['kind']} " + (doc["date"] or "日期待核对")]
        if doc["drugs"]:
            lines.append("出现的药名（不代表正在服用） " + "、".join(doc["drugs"]))
        if any(not row["verified"] for row in doc["rows"]):
            lines.append("含待核对的测量，只解释指标含义，不能推断结果。")
        if doc["topics"]:
            lines.append("涉及指标 " + "、".join(doc["topics"]))
        for row in doc["rows"]:
            found = sorted(
                (r for r in records if r["code"] == row["code"] and r["date"] < doc["date"]),
                key=lambda r: r["date"],
                reverse=True,
            )
            if found and row["verified"]:
                prev = found[0]
                if prev["unit"] == row["unit"] and (len(found) == 1 or found[1]["date"] != prev["date"]):
                    delta = Decimal(row["value"]) - Decimal(prev["value"])
                    suffix = "个百分点" if row["unit"] == "%" else row["unit"]
                    row["change"] = (
                        f"较 {prev['date']} 的 {prev['value']} {prev['unit']}，{delta:+f} {suffix}"
                    )
                else:
                    row["change"] = "同日多值或单位不同，未比较"
            if row["verified"]:
                lines.append(
                    f"{row['label']} {row['value']} {row['unit']} {row['reference']} {row['flag']} "
                    + row["change"]
                )
        facts.append("\n".join(lines)[:1800])
    return facts


def archive(db, docs, records):
    uid, key = g.client.account, g.client.key
    existing = {(r["date"], r["code"]) for r in records}
    known = len(records)
    for doc, raw, ext in docs:
        if not doc["rows"] or doc["protected"]:
            continue
        digest = hashlib.sha256(raw).digest()
        token = hmac.digest(key, digest, "sha256")
        if db.execute("SELECT 1 FROM originals WHERE uid=? AND token=?", (uid, token)).fetchone():
            doc["notice"] = "已归档过这份文件，未重复保存。"
            continue
        if db.execute("SELECT COUNT(*) FROM library WHERE uid=?", (uid,)).fetchone()[0] >= 30:
            doc["notice"] = "资料已满 30 份，本次未保存。"
            continue
        did = secrets.token_urlsafe(16)
        saved = []
        for row in doc["rows"]:
            pair = (doc["date"], row["code"])
            if not doc["date"] or not row["verified"] or pair in existing or known >= profiles.MAX_RECORDS:
                continue
            value = validate_record(dict(row, date=doc["date"]))
            value.update(report_id=did, line=row["line"])
            rid = secrets.token_urlsafe(16)
            blob = profiles._seal(key, json.dumps(value).encode(), uid + rid.encode())
            db.execute("INSERT INTO records VALUES(?,?,?)", (uid, rid, blob))
            known += 1
            saved.append(rid)
            existing.add(pair)
        title = (doc["date"] or "待核对日期") + " · 检验报告"
        summary = [
            f"{r['label']} {r['value']} {r['unit']} 参考 {r['reference']}"
            for r in doc["rows"]
            if r["verified"] and doc["date"]
        ]
        data = dict(title=title, pages=[title + "\n" + "\n".join(summary)], original=ext, records=saved)
        db.execute(
            "INSERT INTO library VALUES(?,?,?)",
            (uid, did, profiles._seal(key, json.dumps(data).encode(), uid + b":library:" + did.encode())),
        )
        db.execute(
            "INSERT INTO originals VALUES(?,?,?,?)",
            (uid, did, token, profiles._seal(key, raw, uid + b":original:" + did.encode())),
        )
        doc.update(
            id=did,
            notice=f"原件已加密归档，新增 {len(saved)} 项测量。"
            + ("日期缺失、同日已有、超限或待核对的指标未写入测量。" if len(saved) < len(doc["rows"]) else ""),
        )
