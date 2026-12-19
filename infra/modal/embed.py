"""DINOv2 identity embeddings on a Modal GPU (docs/plan.md, sections 4 and 15; ticket M2-04).

    modal deploy infra/modal/embed.py

Stateless: images in, one L2-normalised vector per image out (the CLS token after the
final layer norm, 1024 values for ViT-L/14). The worker calls it through
`studio_core.assets.ModalEmbedder`, which names the model it expects; the weights of
EMBED_MODEL are baked into the image so that a cold start downloads nothing.

Deploy-time environment: EMBED_MODEL (default facebook/dinov2-large), EMBED_GPU (default
L4), EMBED_SCALEDOWN_S (default 120).
"""

# No `from __future__ import annotations`: Modal reads the class parameter types at runtime.
import io
import os

import modal

MODEL = os.environ.get("EMBED_MODEL", "facebook/dinov2-large")
GPU = os.environ.get("EMBED_GPU", "L4")
SCALEDOWN_S = int(os.environ.get("EMBED_SCALEDOWN_S", "120"))
CACHE = "/models"


def download_weights() -> None:
    from transformers import AutoImageProcessor, AutoModel

    AutoImageProcessor.from_pretrained(MODEL, cache_dir=CACHE)
    AutoModel.from_pretrained(MODEL, cache_dir=CACHE)


image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch>=2.5", "transformers>=4.46", "pillow>=11")
    .env({"HF_HUB_DISABLE_TELEMETRY": "1", "EMBED_MODEL": MODEL})
    .run_function(download_weights)
)

app = modal.App("studio-embed", image=image)


@app.cls(gpu=GPU, scaledown_window=SCALEDOWN_S, timeout=600)
class DinoEmbedder:
    model_name: str = modal.parameter(default=MODEL)

    @modal.enter()
    def load(self) -> None:
        import torch
        from transformers import AutoImageProcessor, AutoModel

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.processor = AutoImageProcessor.from_pretrained(self.model_name, cache_dir=CACHE)
        self.model = AutoModel.from_pretrained(self.model_name, cache_dir=CACHE)
        self.model.to(self.device).eval()

    @modal.method()
    def embed(self, images: list[bytes]) -> list[list[float]]:
        import torch
        from PIL import Image

        pictures = [Image.open(io.BytesIO(data)).convert("RGB") for data in images]
        inputs = self.processor(images=pictures, return_tensors="pt").to(self.device)
        with torch.inference_mode():
            cls = self.model(**inputs).pooler_output
            cls = torch.nn.functional.normalize(cls.float(), dim=-1)
        return cls.cpu().tolist()
