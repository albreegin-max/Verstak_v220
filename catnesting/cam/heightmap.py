"""Карта высот рельефа: из STL (вид сверху) или из профиля сечения, выдавленного вдоль контура. Без Qt.

depth[iy, ix] — глубина реза в мм от поверхности (0 — не трогать, max — самое глубокое). Сетка в координатах эскиза:
x = x0 + ix·step, y = y0 + iy·step. mask — где рельеф применяется (внутри контура)."""
from __future__ import annotations

import os
import struct
import uuid
from dataclasses import dataclass

import numpy as np


@dataclass
class Heightmap:
    depth: np.ndarray        # (ny, nx) float32, мм вниз от поверхности
    mask: np.ndarray         # (ny, nx) bool
    x0: float
    y0: float
    step: float

    @property
    def shape(self):
        return self.depth.shape

    @property
    def max_depth(self) -> float:
        return float(self.depth[self.mask].max()) if self.mask.any() else 0.0

    def xs(self) -> np.ndarray:
        return self.x0 + np.arange(self.depth.shape[1]) * self.step

    def ys(self) -> np.ndarray:
        return self.y0 + np.arange(self.depth.shape[0]) * self.step

    def save(self, path: str):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        np.savez_compressed(path, depth=self.depth.astype(np.float32), mask=self.mask, geo=np.array([self.x0, self.y0, self.step]))

    @classmethod
    def load(cls, path: str) -> "Heightmap":
        d = np.load(path)
        g = d["geo"]
        return cls(d["depth"].astype(np.float32), d["mask"].astype(bool), float(g[0]), float(g[1]), float(g[2]))


def relief_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "Documents", "CatNesting", "relief")


def relief_path(rid: str) -> str:
    return os.path.join(relief_dir(), f"{rid}.npz")


def new_id() -> str:
    return uuid.uuid4().hex[:8]


# ---------------------------------------------------------------- маска области
def region_mask(loops: list, x0: float, y0: float, step: float, nx: int, ny: int) -> np.ndarray:
    """Растр области из контуров (чётность вложенности: внешний — внутри, дыра — вне)."""
    from PIL import Image, ImageDraw
    m = np.zeros((ny, nx), bool)
    for lp in loops:
        a = np.asarray(lp, float)
        if len(a) < 3:
            continue
        img = Image.new("1", (nx, ny), 0)
        px = [((x - x0) / step, (y - y0) / step) for x, y in a]
        ImageDraw.Draw(img).polygon(px, fill=1)
        m ^= np.asarray(img, bool)
    return m


def grid_for(loops: list, step: float, pad: float = 0.0):
    pts = np.vstack([np.asarray(l, float) for l in loops])
    x0, y0 = pts[:, 0].min() - pad, pts[:, 1].min() - pad
    x1, y1 = pts[:, 0].max() + pad, pts[:, 1].max() + pad
    nx, ny = int((x1 - x0) / step) + 2, int((y1 - y0) / step) + 2
    return x0, y0, nx, ny


# ---------------------------------------------------------------- профиль сечения
def profile_points(kind: str, width: float, depth: float, custom: list | None = None) -> list:
    """Профиль «расстояние от кромки внутрь → глубина»: скос, радиус (четверть окружности), ступень, свой."""
    if kind == "bevel":
        return [(0.0, 0.0), (width, depth)]
    if kind == "round":
        ang = np.linspace(0, np.pi / 2, 24)
        return [(float(width * (1 - np.cos(a))), float(depth * np.sin(a))) for a in ang]
    if kind == "step":
        return [(0.0, 0.0), (1e-3, depth), (width, depth)]
    return sorted((float(a), float(b)) for a, b in (custom or [(0.0, 0.0), (width, depth)]))


def from_profile(loops: list, profile: list, step: float = 0.5) -> Heightmap:
    """Выдавливание профиля вдоль контура: глубина = profile(расстояние от кромки внутрь). За последней точкой — её глубина."""
    from scipy.ndimage import distance_transform_edt
    x0, y0, nx, ny = grid_for(loops, step, pad=step * 2)
    mask = region_mask(loops, x0, y0, step, nx, ny)
    d = distance_transform_edt(mask) * step
    pr = np.asarray(profile, float)
    depth = np.interp(d, pr[:, 0], pr[:, 1]).astype(np.float32)
    depth[~mask] = 0.0
    return Heightmap(depth, mask, x0, y0, step)


# ---------------------------------------------------------------- STL
def load_stl(path: str) -> np.ndarray:
    """Треугольники (N, 3, 3) из двоичного или текстового STL."""
    data = open(path, "rb").read()
    if len(data) >= 84:
        n = struct.unpack("<I", data[80:84])[0]
        if 84 + n * 50 == len(data):
            rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=n, offset=84)
            return rec["v"].astype(np.float64)
    vs = []
    for ln in data.decode("ascii", "ignore").splitlines():
        t = ln.split()
        if len(t) == 4 and t[0] == "vertex":
            vs.append([float(t[1]), float(t[2]), float(t[3])])
    if len(vs) < 3 or len(vs) % 3:
        raise ValueError("Не удалось прочитать STL (нет треугольников).")
    return np.array(vs, float).reshape(-1, 3, 3)


def from_stl(tris: np.ndarray, loops: list, max_depth: float, step: float = 0.5, invert: bool = False, margin: float = 0.0) -> Heightmap:
    """Модель масштабируется по габариту контура (с сохранением пропорций, по центру), вид сверху → карта высот.
    Вершина модели — поверхность (глубина 0), фон и низ модели — max_depth. invert — наоборот (выступы углубляются)."""
    x0, y0, nx, ny = grid_for(loops, step, pad=step * 2)
    mask = region_mask(loops, x0, y0, step, nx, ny)
    ys_, xs_ = np.where(mask)
    bx0, bx1 = x0 + xs_.min() * step + margin, x0 + xs_.max() * step - margin
    by0, by1 = y0 + ys_.min() * step + margin, y0 + ys_.max() * step - margin
    T = np.asarray(tris, float)
    mn, mx = T.reshape(-1, 3).min(0), T.reshape(-1, 3).max(0)
    sc = min((bx1 - bx0) / max(mx[0] - mn[0], 1e-9), (by1 - by0) / max(mx[1] - mn[1], 1e-9))
    P = T.copy()
    P[..., 0] = (P[..., 0] - (mn[0] + mx[0]) / 2) * sc + (bx0 + bx1) / 2
    P[..., 1] = (P[..., 1] - (mn[1] + mx[1]) / 2) * sc + (by0 + by1) / 2
    zr = max(mx[2] - mn[2], 1e-9)
    P[..., 2] = (P[..., 2] - mn[2]) / zr                      # 0..1, 1 — вершина
    zb = np.full((ny, nx), -1.0)
    for t in P:
        px = (t[:, 0] - x0) / step
        py = (t[:, 1] - y0) / step
        ix0, ix1 = max(int(np.floor(px.min())), 0), min(int(np.ceil(px.max())), nx - 1)
        iy0, iy1 = max(int(np.floor(py.min())), 0), min(int(np.ceil(py.max())), ny - 1)
        if ix1 < ix0 or iy1 < iy0:
            continue
        den = (py[1] - py[2]) * (px[0] - px[2]) + (px[2] - px[1]) * (py[0] - py[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(ix0, ix1 + 1), np.arange(iy0, iy1 + 1))
        a = ((py[1] - py[2]) * (gx - px[2]) + (px[2] - px[1]) * (gy - py[2])) / den
        b = ((py[2] - py[0]) * (gx - px[2]) + (px[0] - px[2]) * (gy - py[2])) / den
        c = 1 - a - b
        ok = (a >= -1e-9) & (b >= -1e-9) & (c >= -1e-9)
        if not ok.any():
            continue
        z = a * t[0, 2] + b * t[1, 2] + c * t[2, 2]
        sub = zb[iy0:iy1 + 1, ix0:ix1 + 1]
        np.maximum(sub, np.where(ok, z, -1.0), out=sub)
    h = np.where(zb >= 0, zb, 0.0)                              # фон — как низ модели
    depth = ((1.0 - h) * max_depth).astype(np.float32)
    if invert:
        depth = (max_depth - depth).astype(np.float32)
    depth[~mask] = 0.0
    return Heightmap(depth, mask, x0, y0, step)
