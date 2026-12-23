"""The figures of a clip on a Modal GPU (docs/plan.md, section 15; ticket M6-02, ADR 0016).

    modal deploy infra/modal/track.py

Stateless: a clip and a few descriptions in; for each image looked at, the figures Grounding
DINO finds (a box as parts of the image, how sure it is, which description found it) and the
DINOv2 vector of each, out. Following them from one image to the next is done by the studio
(`studio_core.perception.tracking`), where it is tested. The weights are baked into the image.

Deploy-time environment: TRACK_DETECTOR (default IDEA-Research/grounding-dino-tiny),
EMBED_MODEL (default facebook/dinov2-large, the same as embed.py), TRACK_GPU (default L4),
TRACK_SCALEDOWN_S (default 60).
"""

# No `from __future__ import annotations`: Modal reads the class parameter types at runtime.
import os
import subprocess
import tempfile

import modal

DETECTOR = os.environ.get("TRACK_DETECTOR", "IDEA-Research/grounding-dino-tiny")
EMBEDDER = os.environ.get("EMBED_MODEL", "facebook/dinov2-large")
GPU = os.environ.get("TRACK_GPU", "L4")
SCALEDOWN_S = int(os.environ.get("TRACK_SCALEDOWN_S", "60"))
CACHE = "/models"


def download_weights() -> None:
    from transformers import (
        AutoImageProcessor,
        AutoModel,
        AutoModelForZeroShotObjectDetection,
        AutoProcessor,
    )

    AutoProcessor.from_pretrained(DETECTOR, cache_dir=CACHE)
    AutoModelForZeroShotObjectDetection.from_pretrained(DETECTOR, cache_dir=CACHE)
    AutoImageProcessor.from_pretrained(EMBEDDER, cache_dir=CACHE)
    AutoModel.from_pretrained(EMBEDDER, cache_dir=CACHE)


image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg")
    .pip_install("torch>=2.5", "transformers>=4.51", "pillow>=11")
    .env({"HF_HUB_DISABLE_TELEMETRY": "1", "TRACK_DETECTOR": DETECTOR, "EMBED_MODEL": EMBEDDER})
    .run_function(download_weights)
)

app = modal.App("studio-track", image=image)


def images_of(clip: bytes, per_s: float) -> list:
    """`per_s` images a second, the first at 0."""
    from pathlib import Path

    from PIL import Image

    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "clip.mp4"
        source.write_bytes(clip)
        subprocess.run(
            [
                *("ffmpeg", "-v", "error", "-i", str(source)),
                *("-vf", f"fps={per_s}:round=up", str(Path(tmp) / "%05d.png")),
            ],
            check=True,
            timeout=120,
        )
        return [Image.open(p).convert("RGB") for p in sorted(Path(tmp).glob("*.png"))]


@app.cls(gpu=GPU, scaledown_window=SCALEDOWN_S, timeout=600)
class FigureTracker:
    @modal.enter()
    def load(self) -> None:
        import torch
        from transformers import (
            AutoImageProcessor,
            AutoModel,
            AutoModelForZeroShotObjectDetection,
            AutoProcessor,
        )

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.reader = AutoProcessor.from_pretrained(DETECTOR, cache_dir=CACHE)
        self.detector = AutoModelForZeroShotObjectDetection.from_pretrained(
            DETECTOR, cache_dir=CACHE
        )
        self.processor = AutoImageProcessor.from_pretrained(EMBEDDER, cache_dir=CACHE)
        self.embedder = AutoModel.from_pretrained(EMBEDDER, cache_dir=CACHE)
        for model in (self.detector, self.embedder):
            model.to(self.device).eval()

    def _vectors(self, crops: list) -> list[list[float]]:
        import torch

        if not crops:
            return []
        inputs = self.processor(images=crops, return_tensors="pt").to(self.device)
        with torch.inference_mode():
            cls = self.embedder(**inputs).pooler_output
            cls = torch.nn.functional.normalize(cls.float(), dim=-1)
        return cls.cpu().tolist()

    def _found(self, picture, words: list[str], min_score: float) -> list[dict]:
        """The figures of an image, by each description in turn."""
        import torch

        found = []
        for n, text in enumerate(words):
            query = text.lower().rstrip(" .") + "."
            inputs = self.reader(images=picture, text=query, return_tensors="pt").to(self.device)
            with torch.inference_mode():
                outputs = self.detector(**inputs)
            [seen] = self.reader.post_process_grounded_object_detection(
                outputs,
                inputs.input_ids,
                threshold=min_score,
                text_threshold=min_score,
                target_sizes=[picture.size[::-1]],
            )
            for box, score in zip(seen["boxes"].tolist(), seen["scores"].tolist(), strict=True):
                found.append({"corners": box, "score": float(score), "sought": n})
        return found

    @modal.method()
    def figures(self, clip: bytes, words: list[str], per_s: float, min_score: float) -> list[dict]:
        frames = []
        for n, picture in enumerate(images_of(clip, per_s)):
            width, height = picture.size
            found = []
            for f in self._found(picture, words, min_score):
                x0, y0 = max(f["corners"][0], 0), max(f["corners"][1], 0)
                x1, y1 = min(f["corners"][2], width), min(f["corners"][3], height)
                if x1 - x0 >= 8 and y1 - y0 >= 8:
                    found.append((f, (x0, y0, x1, y1)))
            vectors = self._vectors([picture.crop(tuple(map(int, c))) for _, c in found])
            frames.append(
                {
                    "at_s": n / per_s,
                    "figures": [
                        {
                            "box": [
                                c[0] / width,
                                c[1] / height,
                                (c[2] - c[0]) / width,
                                (c[3] - c[1]) / height,
                            ],
                            "score": f["score"],
                            "sought": f["sought"],
                            "vector": vector,
                        }
                        for (f, c), vector in zip(found, vectors, strict=True)
                    ],
                }
            )
        return frames
