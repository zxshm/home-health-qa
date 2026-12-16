"""
本地OCR服务模块 - 基于PaddleOCR的图片文字识别
无需API Key，完全本地运行，支持中英文混合识别
"""
import os
import io
import base64
import time
import threading

try:
    from paddleocr import PaddleOCR
    import numpy as np
    from PIL import Image
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False
    print("警告: 本地OCR依赖未安装，请运行: pip install paddlepaddle paddleocr pillow numpy")


class LocalOCRService:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        self.ocr_engine = None
        self.is_ready = False

        if OCR_AVAILABLE:
            self._initialize()

        self._initialized = True

    def _initialize(self):
        print("=" * 50)
        print("🔧 初始化本地PaddleOCR服务...")

        try:
            t0 = time.time()

            self.ocr_engine = PaddleOCR(
                use_angle_cls=True,
                lang='ch',
                use_gpu=False,
                show_log=False,
                det_db_thresh=0.3,
                det_db_box_thresh=0.5,
                rec_batch_num=6
            )

            self.is_ready = True
            elapsed = time.time() - t0

            print(f"✅ 本地OCR服务初始化完成!")
            print(f"   加载耗时: {elapsed:.1f} 秒")
            print(f"   支持语言: 中英文混合")
            print(f"   运行模式: CPU")

        except Exception as e:
            print(f"❌ 本地OCR服务初始化失败: {e}")
            self.is_ready = False

    def recognize_from_bytes(self, image_bytes) -> dict:
        if not self.is_ready or not self.ocr_engine:
            return {
                "success": False,
                "error": "OCR服务未就绪"
            }

        try:
            t0 = time.time()

            image_stream = io.BytesIO(image_bytes)
            image = Image.open(image_stream).convert('RGB')
            img_array = np.array(image)

            result = self.ocr_engine.ocr(img_array, cls=True)

            recognize_time = time.time() - t0

            text_lines = []
            confidence_scores = []

            if result and result[0]:
                for line in result[0]:
                    if len(line) >= 2:
                        text = line[1][0]
                        conf = line[1][1] if isinstance(line[1][1], (int, float)) else 0
                        text_lines.append(text)
                        confidence_scores.append(conf)

            full_text = '\n'.join(text_lines)
            avg_confidence = sum(confidence_scores) / len(confidence_scores) if confidence_scores else 0

            print(f"📊 本地OCR识别耗时: {recognize_time*1000:.0f}ms, 识别{len(text_lines)}行文字, 置信度:{avg_confidence:.2%}")

            if full_text.strip():
                return {
                    "success": True,
                    "text": full_text.strip(),
                    "line_count": len(text_lines),
                    "confidence": round(avg_confidence, 4),
                    "engine": "PaddleOCR"
                }
            else:
                return {
                    "success": False,
                    "error": "未能识别到文字内容，请确保图片清晰"
                }

        except Exception as e:
            return {
                "success": False,
                "error": "图片识别失败"
            }

    def recognize_from_base64(self, base64_string) -> dict:
        try:
            image_bytes = base64.b64decode(base64_string)
            return self.recognize_from_bytes(image_bytes)
        except Exception as e:
            return {"success": False, "error": "图片解码失败"}

    def get_status(self) -> dict:
        return {
            'is_ready': self.is_ready,
            'ocr_available': OCR_AVAILABLE,
            'engine': 'PaddleOCR' if self.is_ready else None,
            'lang': '中英文混合',
            'mode': 'CPU本地'
        }


local_ocr_service = LocalOCRService()


def get_local_ocr_service() -> LocalOCRService:
    return local_ocr_service


def ocr_image(image_bytes) -> dict:
    t0 = time.time()
    result = local_ocr_service.recognize_from_bytes(image_bytes)
    elapsed = time.time() - t0
    print(f"⏱️  总OCR处理耗时: {elapsed*1000:.0f}ms")
    return result


def ocr_image_base64(base64_string) -> dict:
    return local_ocr_service.recognize_from_base64(base64_string)
