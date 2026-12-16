"""轻量 OCR。先按文本框中心与高度恢复同一行，再交给用户复核。"""
from io import BytesIO
from threading import Lock


def join_lines(boxes):
    cells = []
    for points, text, confidence in boxes:
        ys = [point[1] for point in points]
        cells.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(p[0] for p in points),
                      text, float(confidence)))
    lines = []
    for cell in sorted(cells):
        if not lines or abs(cell[0] - lines[-1][0][0]) > 0.48 * min(cell[1], lines[-1][0][1]):
            lines.append([])
        lines[-1].append(cell)
    return [{"text": " ".join(c[3] for c in sorted(row, key=lambda x: x[2])),
             "confidence": round(min(c[4] for c in row), 3)} for row in lines]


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

    def recognize_from_bytes(self, data):
        if self.engine is None:
            return {"success": False, "error": "请先安装 requirements-rapidocr.txt 中的依赖"}
        import numpy as np
        from PIL import Image, ImageOps
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 16000000:
                return {"success": False, "error": "图片分辨率过高，请先裁剪报告区域"}
            rgb = ImageOps.exif_transpose(image).convert("RGB")
            with self.lock:
                boxes, _ = self.engine(np.array(rgb)[:, :, ::-1].copy())
        rows = join_lines(boxes or [])
        if not rows:
            return {"success": False, "error": "图片没有可识别的文字"}
        return {"success": True, "text": "\n".join(row["text"] for row in rows),
                "engine": "RapidOCR", "line_count": len(rows),
                "line_confidence": [row["confidence"] for row in rows],
                "confidence": min(row["confidence"] for row in rows)}
