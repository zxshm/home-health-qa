"""轻量 OCR。先按文本框中心与高度恢复同一行，再交给用户复核。"""

from io import BytesIO
from threading import Lock


def join_lines(boxes, retry=None):
    cells = []
    for points, text, confidence in boxes:
        ys = [point[1] for point in points]
        cells.append(
            ((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(p[0] for p in points), text, float(confidence))
        )
    lines = []
    for cell in sorted(cells):
        if not lines or abs(cell[0] - lines[-1][0][0]) > 0.48 * min(cell[1], lines[-1][0][1]):
            lines.append([])
        lines[-1].append(cell)
    rows = []
    for row in lines:
        text = " ".join(c[3] for c in sorted(row, key=lambda x: x[2]))
        result = {"text": text, "confidence": round(min(c[4] for c in row), 3)}
        if retry:
            retry(result, row)
        rows.append(result)
    return rows


def read_units(engine, pixels):
    """对单位缺失的指标整行重读。只在原文与重读唯一差异为可验证单位时采纳。"""
    import re
    import unicodedata
    from measurements import report_drafts
    from medical_terms import find_indicators

    def compact(text):
        return "".join(unicodedata.normalize("NFKC", text).split())

    remaining = 12

    def retry(result, row):
        nonlocal remaining
        original = compact(result["text"])
        if (
            not remaining
            or not re.search(r"\d$", original)
            or not find_indicators(original)
            or report_drafts(result["text"])["rows"]
        ):
            return
        remaining -= 1
        top = int(min(c[0] - 0.7 * c[1] for c in row))
        bottom = int(max(c[0] + 0.7 * c[1] for c in row))
        strip = pixels[max(0, top) : bottom, :]
        if not strip.size or strip.shape[1] > 48 * strip.shape[0]:
            return
        try:
            candidates, _ = engine.text_recognizer([strip])
            value, confidence = candidates[0][:2]
        except (AttributeError, IndexError, ValueError, RuntimeError, TypeError):
            return
        # 允许在数值和参考范围之间补单位，数字、范围和项目名必须逐字相同。
        import difflib
        value = compact(value)
        if confidence < .7:
            return
        changes=[a for a in difflib.SequenceMatcher(None,original,value,autojunk=False).get_opcodes() if a[0]!="equal"]
        if len(changes)!=1:
            return
        op,start,end,i,j=changes[0]
        if op!="insert" or not re.fullmatch(r"[a-zA-Zμµ%/°℃]+",value[i:j]):
            return
        plain=unicodedata.normalize("NFKC",result["text"])
        offsets=[m.start() for m in re.finditer(r"\S",plain)]+[len(plain)]
        combined=plain[:offsets[start]]+" "+value[i:j]+" "+plain[offsets[start]:]
        if len(report_drafts(combined)["rows"]) == 1:
            result.update(
                text=combined,
                original=result["text"],
                confidence=min(result["confidence"], round(float(confidence), 3)),
            )

    return retry


class RapidService:
    def __init__(self):
        self.lock = Lock()
        try:
            from rapidocr_onnxruntime import RapidOCR

            self.engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        except (ImportError, OSError, RuntimeError):
            self.engine = None

    def get_status(self):
        return {"engine": "RapidOCR", "is_ready": self.engine is not None, "lang": "中英文"}

    def recognize_from_bytes(self, data, report=False):
        if self.engine is None:
            return {"success": False, "error": "请先安装 requirements-rapidocr.txt 中的依赖"}
        import numpy as np
        from PIL import Image, ImageOps

        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 16000000:
                return {"success": False, "error": "图片分辨率过高，请先裁剪报告区域"}
            rgb = ImageOps.exif_transpose(image).convert("RGB")
            with self.lock:
                pixels = np.array(rgb)[:, :, ::-1].copy()
                boxes, _ = self.engine(pixels)
                rows = join_lines(boxes or [], read_units(self.engine, pixels) if report else None)
        if not rows:
            return {"success": False, "error": "图片没有可识别的文字"}
        return {
            "success": True,
            "text": "\n".join(row["text"] for row in rows),
            "original": "\n".join(row.get("original", row["text"]) for row in rows),
            "retried": sum("original" in row for row in rows),
            "engine": "RapidOCR",
            "line_count": len(rows),
            "line_confidence": [row["confidence"] for row in rows],
            "confidence": min(row["confidence"] for row in rows),
        }
