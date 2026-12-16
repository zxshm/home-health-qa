"""可选的 CPU 量化向量模型，使用与原多语言 MiniLM 相同的归一化均值池化。"""
import os
import tempfile
from pathlib import Path

from rag_store import MODEL, digest

REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
FILES = {
    "tokenizer.json": "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8",
    "onnx/model_quint8_avx2.onnx": "98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f",
}


def model_files(download=False):
    base = Path(os.getenv("HEALTH_MODEL_CACHE", Path.home() / ".cache" / "home-health-qa")) / REVISION
    result = []
    for name, expected in FILES.items():
        path = base / Path(name).name
        if not path.is_file() or digest(path) != expected:
            if not download:
                raise FileNotFoundError("请先构建量化向量索引")
            import requests
            base.mkdir(parents=True, exist_ok=True)
            url = f"https://huggingface.co/sentence-transformers/{MODEL}/resolve/{REVISION}/{name}"
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                dest = Path(tmp) / path.name
                with requests.get(url, stream=True, timeout=(15, 90)) as response:
                    response.raise_for_status()
                    with dest.open("wb") as f:
                        for block in response.iter_content(1024 * 512):
                            f.write(block)
                if digest(dest) != expected:
                    raise ValueError("模型文件校验失败")
                os.replace(dest, path)
        result.append(path)
    return result


class OnnxEncoder:
    def __init__(self, download=False):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        tokenizer, model = model_files(download)
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.tokenizer.enable_truncation(max_length=128)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("<pad>"), pad_token="<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        self.session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])

    def get_sentence_embedding_dimension(self):
        return 384

    def encode(self, texts, **options):
        import numpy as np
        chunks = []
        for start in range(0, len(texts), 24):
            tokens = self.tokenizer.encode_batch(texts[start:start+24])
            ids = np.asarray([t.ids for t in tokens], dtype=np.int64)
            mask = np.asarray([t.attention_mask for t in tokens], dtype=np.int64)
            inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            hidden = self.session.run(None, {f.name: inputs[f.name] for f in self.session.get_inputs()})[0]
            pooled = (hidden * mask[:, :, None].astype("float32")).sum(axis=1)
            chunks.append(pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9))
        return np.vstack(chunks)
