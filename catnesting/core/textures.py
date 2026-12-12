"""Условные текстуры плитных материалов (рисуются программой, без внешних файлов): ЛДСП однотонная и под дерево,
фанера, МДФ, ХДФ. Плитка 256×256 бесшовная; волокна идут вдоль оси X (горизонтально)."""
from __future__ import annotations

import base64
import io

import numpy as np
from PIL import Image

SIZE = 256
KINDS = ["plain", "wood", "plywood", "mdf", "hdf"]
KIND_NAMES = {"plain": "Однотонная (ЛДСП)", "wood": "Дерево (ЛДСП под дерево)", "plywood": "Фанера",
              "mdf": "МДФ", "hdf": "ХДФ", "image": "Своя картинка"}


def _hex(c: str) -> np.ndarray:
    c = c.lstrip("#")
    if len(c) != 6:
        c = "cccccc"
    return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], float)


def _noise(rng, size: int, sx: float, sy: float) -> np.ndarray:
    """Бесшовный шум 0..1: белый шум, отфильтрованный по частоте (sx, sy — длина «пятна» в пикселях по X и Y)."""
    w = rng.standard_normal((size, size))
    F = np.fft.rfft2(w)
    fy = np.fft.fftfreq(size)[:, None]
    fx = np.fft.rfftfreq(size)[None, :]
    F *= np.exp(-0.5 * ((fx * sx) ** 2 + (fy * sy) ** 2) * (2 * np.pi) ** 2 / 4)
    n = np.fft.irfft2(F, s=(size, size))
    n -= n.min()
    return n / max(float(n.max()), 1e-9)


def make_texture(kind: str, color: str = "#d9c3a0", size: int = SIZE, seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    base = _hex(color)
    y = np.arange(size)[:, None] / size
    if kind == "wood":
        warp = _noise(rng, size, 90, 18)                       # плавный изгиб годовых колец
        rings = 0.5 + 0.5 * np.sin(2 * np.pi * (9 * y + 0.8 * warp))
        streak = _noise(rng, size, 60, 1.6)                    # длинные тонкие прожилки вдоль волокон
        tone = 0.80 + 0.14 * rings + 0.12 * (streak - 0.5)
    elif kind == "plywood":
        bands = np.floor(y * 7) % 2                            # слои шпона
        veneer = 0.90 + 0.06 * bands
        streak = _noise(rng, size, 70, 2.0)
        lines = (np.abs(((y * 7) % 1.0) - 0.0) < 0.012).astype(float) * 0.22
        tone = veneer + 0.14 * (streak - 0.5) - lines
    elif kind == "mdf":
        tone = 0.93 + 0.05 * (_noise(rng, size, 1.2, 1.2) - 0.5) * 2 + 0.025 * (_noise(rng, size, 30, 30) - 0.5)
    elif kind == "hdf":
        tone = 0.90 + 0.10 * (_noise(rng, size, 0.9, 0.9) - 0.5) * 2 + 0.03 * (_noise(rng, size, 40, 8) - 0.5)
    else:                                                      # plain
        tone = 1.0 + 0.025 * (_noise(rng, size, 1.0, 1.0) - 0.5) * 2
    img = np.clip(base[None, None, :] * np.clip(tone, 0, 1.3)[:, :, None], 0, 255).astype(np.uint8)
    return Image.fromarray(img, "RGB")


def to_b64(img: Image.Image, max_side: int = 256) -> str:
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def from_b64(data: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")


def material_tile(texture: str, color: str, image_b64: str = "", vertical: bool = False) -> Image.Image:
    """Плитка для листа: волокна вдоль длины листа (горизонтально) или вдоль ширины (вертикально)."""
    if texture == "image" and image_b64:
        try:
            img = from_b64(image_b64)
        except Exception:  # noqa: BLE001
            img = make_texture("plain", color)
    else:
        img = make_texture(texture if texture in KINDS else "plain", color)
    return img.rotate(90, expand=True) if vertical else img


def luminance(img: Image.Image) -> float:
    a = np.asarray(img.resize((16, 16)), float)
    return float((0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]).mean())
