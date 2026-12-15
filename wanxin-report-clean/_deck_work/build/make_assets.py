# -*- coding: utf-8 -*-
"""从原 PPT 导出的页面图里提取素材：拟合背景渐变 + 裁出截图。"""
import numpy as np
from PIL import Image

SRC = r"E:\Desktop\wanxin-report-clean\_deck_work\pages\p05_0_X17.jpg"
OUT_BG = r"E:\Desktop\wanxin-report-clean\_deck_work\build\bg.png"
OUT_SHOT = r"E:\Desktop\wanxin-report-clean\_deck_work\build\shot.png"

W, H = 2667, 1504
im = Image.open(SRC).convert("RGB")
a = np.asarray(im).astype(np.float64)

# ---------- 1. 取边框上的“纯背景”采样点 ----------
pts = []
for x in range(0, W, 7):
    for y in list(range(2, 60, 4)) + list(range(H - 60, H - 2, 4)):
        pts.append((x, y))
for y in range(0, H, 7):
    for x in list(range(2, 60, 4)) + list(range(W - 60, W - 2, 4)):
        pts.append((x, y))

xs = np.array([p[0] for p in pts], dtype=float) / W
ys = np.array([p[1] for p in pts], dtype=float) / H
vals = np.array([a[p[1], p[0]] for p in pts])

# ---------- 2. 双线性拟合 R/G/B ----------
A = np.stack([np.ones_like(xs), xs, ys, xs * ys], axis=1)
coef, *_ = np.linalg.lstsq(A, vals, rcond=None)
resid = np.abs(A @ coef - vals).mean()
print("bg fit residual (0-255):", round(float(resid), 2))

# 生成同尺寸背景图
gx, gy = np.meshgrid(np.linspace(0, 1, 1600), np.linspace(0, 1, 900))
Ag = np.stack([np.ones_like(gx), gx, gy, gx * gy], axis=-1)
bg = Ag @ coef
bg = np.clip(bg, 0, 255).astype(np.uint8)
Image.fromarray(bg).save(OUT_BG)
print("bg.png", bg.shape)

# ---------- 3. 裁截图卡片（页面 200px = 1in；卡面 1644..2525 / 360..1141） ----------
box = (1644, 360, 2525, 1141)
crop = im.crop(box)
crop.save(OUT_SHOT)
print("shot.png", crop.size, "aspect", round(crop.size[0] / crop.size[1], 4))

