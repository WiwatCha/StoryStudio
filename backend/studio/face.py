"""Face likeness for realistic characters: YuNet finds faces, SFace turns each into 128 numbers, and the cosine
between a shot's face and the character's reference faces is the score (OpenCV Zoo models, Apache 2.0 / MIT).
Anime faces are not scored: these models are trained on photos of real people."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

MIN_FACE = 40  # pixels: smaller faces give unreliable numbers


@lru_cache(maxsize=2)
def _models(model_dir: str):
    d = Path(model_dir)
    det = cv2.FaceDetectorYN.create(str(d / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.8, 0.3, 50)
    rec = cv2.FaceRecognizerSF.create(str(d / "face_recognition_sface_2021dec.onnx"), "")
    return det, rec


def faces(path: str, model_dir: str) -> list[dict]:
    """Every face big enough to measure: box, detector confidence and a unit-length embedding."""
    img = cv2.imread(str(path))
    if img is None:
        return []
    det, rec = _models(model_dir)
    h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, found = det.detect(img)
    out = []
    for f in (found if found is not None else []):
        if min(f[2], f[3]) < MIN_FACE:
            continue
        e = rec.feature(rec.alignCrop(img, f)).flatten()
        out.append({"box": [float(x) for x in f[:4]], "conf": float(f[14]), "emb": e / np.linalg.norm(e)})
    return sorted(out, key=lambda x: -x["box"][2] * x["box"][3])


def score(path: str, refs: list[str], model_dir: str) -> float | None:
    """Best cosine between the largest face in the image and any reference face; None when there is no face."""
    shot = faces(path, model_dir)
    ref = [f["emb"] for r in refs for f in faces(r, model_dir)[:1]]
    if not shot or not ref:
        return None
    return round(max(float(shot[0]["emb"] @ r) for r in ref), 3)
