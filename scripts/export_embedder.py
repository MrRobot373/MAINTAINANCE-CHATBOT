"""Rebuild models/all-MiniLM-L6-v2/model.onnx from the upstream weights.

Only needed when changing the embedding model. Not a runtime dependency:

    pip install torch transformers onnx onnxruntime
    python scripts/export_embedder.py
"""

import tempfile
from pathlib import Path

import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModel, AutoTokenizer

SOURCE = "sentence-transformers/all-MiniLM-L6-v2"
TARGET = Path(__file__).resolve().parent.parent / "models" / "all-MiniLM-L6-v2"


class SentenceEncoder(torch.nn.Module):
    """Transformer + mean pooling + L2 normalisation, in one graph."""

    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, input_ids, attention_mask):
        hidden = self.model(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
        mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
        pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
        return torch.nn.functional.normalize(pooled, dim=-1)


def main():
    tokenizer = AutoTokenizer.from_pretrained(SOURCE)
    encoder = SentenceEncoder(AutoModel.from_pretrained(SOURCE, attn_implementation="eager")).eval()
    sample = tokenizer(["engine overheating", "the boom will not move"], padding=True, return_tensors="pt")
    axes = {0: "batch", 1: "sequence"}
    with tempfile.TemporaryDirectory() as tmp:
        full = str(Path(tmp) / "fp32.onnx")
        torch.onnx.export(
            encoder,
            (sample["input_ids"], sample["attention_mask"]),
            full,
            input_names=["input_ids", "attention_mask"],
            output_names=["embedding"],
            dynamic_axes={"input_ids": axes, "attention_mask": axes, "embedding": {0: "batch"}},
            opset_version=17,
            dynamo=False,
        )
        quantize_dynamic(full, str(TARGET / "model.onnx"), weight_type=QuantType.QInt8)
    tokenizer.backend_tokenizer.save(str(TARGET / "tokenizer.json"))


if __name__ == "__main__":
    main()
