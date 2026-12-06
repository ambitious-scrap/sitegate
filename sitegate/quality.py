"""Optics-first gate: measure whether a photo can support a reading at all,
before spending a model call. Also image helpers (enhance, crop, QR)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .schemas import ImageQuality

# Conservative optics heuristics; not tuned against a labelled photo set.
SHARP_UNUSABLE = 25.0
SHARP_MARGINAL = 80.0
GLARE_MARGINAL = 0.04
GLARE_UNUSABLE = 0.20
MAX_SIDE = 2000


def load(path: str | Path) -> np.ndarray:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot read image: {path}")
    h, w = img.shape[:2]
    s = MAX_SIDE / max(h, w)
    if s < 1:
        img = cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    return img


def assess(path: str | Path) -> ImageQuality:
    img = load(path)
    return assess_image(img, str(path))


def assess_image(img: np.ndarray, path: str) -> ImageQuality:
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # normalise to ~1000px so the sharpness score is comparable across phones
    h, w = grey.shape
    s = 1000 / max(h, w)
    g = cv2.resize(grey, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
    glare = float((g >= 250).mean())
    issues = []
    if sharp < SHARP_MARGINAL:
        issues.append(f"blur: sharpness {sharp:.0f} < {SHARP_MARGINAL:.0f}")
    if glare > GLARE_MARGINAL:
        issues.append(f"glare: {glare:.1%} of pixels saturated")
    if min(h, w) < 480:
        issues.append(f"low resolution {w}x{h}")
    if sharp < SHARP_UNUSABLE or glare > GLARE_UNUSABLE:
        verdict = "unusable"
    elif issues:
        verdict = "marginal"
    else:
        verdict = "usable"
    return ImageQuality(path=str(path), width=img.shape[1], height=img.shape[0],
                        sharpness=round(sharp, 1), glare_fraction=round(glare, 4),
                        verdict=verdict, issues=issues,
                        glare_side=_glare_side(g >= 250) if glare > GLARE_MARGINAL else None)


def clahe(img: np.ndarray) -> np.ndarray:
    """Local contrast equalisation. Cannot recover pixels lost to glare."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(l)
    return cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)


def glare_side(img: np.ndarray) -> str | None:
    """Which part of the frame the glare sits in, to phrase a retake instruction."""
    return _glare_side(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) >= 250)


def _glare_side(mask: np.ndarray) -> str | None:
    if mask.mean() < 0.01:
        return None
    ys, xs = np.nonzero(mask)
    cy, cx = ys.mean() / mask.shape[0], xs.mean() / mask.shape[1]
    v = "upper" if cy < 0.4 else "lower" if cy > 0.6 else "middle"
    h = "left" if cx < 0.4 else "right" if cx > 0.6 else "centre"
    return f"{v}-{h}"


def valid_box(box: object) -> bool:
    return (
        isinstance(box, list) and len(box) == 4
        and all(type(value) is int and 0 <= value <= 1000 for value in box)
        and box[0] < box[2] and box[1] < box[3]
    )


def crop_bounds(shape: tuple[int, ...], box: list[int], pad: float = 0.04) -> tuple[int, int, int, int]:
    """Convert [ymin,xmin,ymax,xmax] to padded image pixel bounds."""
    if not valid_box(box):
        raise ValueError("invalid normalized evidence box")
    h, w = shape[:2]
    y0, x0, y1, x1 = box
    return (
        max(0, int((y0 / 1000 - pad) * h)), max(0, int((x0 / 1000 - pad) * w)),
        min(h, max(1, int(np.ceil((y1 / 1000 + pad) * h)))),
        min(w, max(1, int(np.ceil((x1 / 1000 + pad) * w)))),
    )


def crop_box(img: np.ndarray, box: list[int], pad: float = 0.04) -> np.ndarray:
    y0, x0, y1, x1 = crop_bounds(img.shape, box, pad)
    return img[y0:y1, x0:x1]


def encode_jpeg(img: np.ndarray, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("jpeg encode failed")
    return buf.tobytes()


def decode_qr(img: np.ndarray) -> list[dict]:
    """Deterministic room-tag reading. Returns tags found in this frame."""
    det = cv2.QRCodeDetector()
    out = []
    try:
        ok, texts, pts, _ = det.detectAndDecodeMulti(img)
    except cv2.error:
        ok, texts, pts = False, [], None
    if not ok:
        try:
            text, points, _ = det.detectAndDecode(img)
        except cv2.error:
            return out
        texts, pts = [text], points
    h, w = img.shape[:2]
    for text, points in zip(texts, pts if pts is not None else (), strict=False):
        if not text:
            continue
        ys, xs = points[:, 1], points[:, 0]
        box = [max(0, int(ys.min() / h * 1000)), max(0, int(xs.min() / w * 1000)),
               min(1000, int(np.ceil(ys.max() / h * 1000))), min(1000, int(np.ceil(xs.max() / w * 1000)))]
        if valid_box(box):
            out.append({"text": text, "method": "qr", "bbox": box})
    return out
