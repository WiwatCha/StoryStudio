"""Face likeness for realistic characters: YuNet finds faces, SFace turns each into 128 numbers, and the cosine
between a shot's face and the character's reference faces is the score (OpenCV Zoo models, Apache 2.0 / MIT).
Anime faces are not scored: these models are trained on photos of real people."""
from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

MIN_FACE = 40  # pixels: smaller faces give unreliable numbers
LOCK = threading.Lock()  # the OpenCV models are shared and not thread-safe
_REFS: dict = {}  # (path, mtime) -> embedding or None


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
    out = []
    with LOCK:
        det, rec = _models(model_dir)
        h, w = img.shape[:2]
        det.setInputSize((w, h))
        _, found = det.detect(img)
        for f in (found if found is not None else []):
            if min(f[2], f[3]) < MIN_FACE:
                continue
            e = rec.feature(rec.alignCrop(img, f)).flatten()
            n = float(np.linalg.norm(e))
            if n > 0:
                out.append({"box": [float(x) for x in f[:4]], "conf": float(f[14]), "emb": e / n})
    return sorted(out, key=lambda x: -x["box"][2] * x["box"][3])


def ref_embedding(path: str, model_dir: str):
    """The reference's largest face, computed once per file version."""
    try:
        key = (str(path), Path(path).stat().st_mtime)
    except OSError:
        return None
    if key not in _REFS:
        f = faces(path, model_dir)
        _REFS[key] = f[0]["emb"] if f else None
    return _REFS[key]


def score(path: str, refs: list[str], model_dir: str):
    """Best cosine between the largest face in the image and any reference face; None when the image shows no
    measurable face; False when no reference has one (the shot cannot be scored at all)."""
    ref = [e for e in (ref_embedding(r, model_dir) for r in refs) if e is not None]
    if not ref:
        return False
    shot = faces(path, model_dir)
    if not shot:
        return None
    return round(max(float(shot[0]["emb"] @ r) for r in ref), 3)
