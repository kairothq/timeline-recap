"""Maintainers only: rebuilds data/earth.jpg.
usage: build_earth.py <bmng.jpg> <shadedrelief.jpg> <blue-marble-bathymetry.jpg>
NASA Blue Marble color, sharpened on land with Natural Earth shaded relief, over NASA sea-floor shading."""
import sys
from pathlib import Path
import cv2, numpy as np
W, H = 10800, 5400
day, relief, bathy = (cv2.resize(cv2.imread(p), (W, H), interpolation=cv2.INTER_CUBIC).astype(np.float32) for p in sys.argv[1:4])
g = cv2.cvtColor(relief, cv2.COLOR_BGR2GRAY)
detail = g - cv2.GaussianBlur(g, (0, 0), 8)
sea = np.clip((relief[..., 0] - relief[..., 2] - 25) / 20, 0, 1)            # the relief map paints water plain blue
sea = cv2.GaussianBlur(sea, (0, 0), 1.0)[..., None]
land = np.clip(day * 1.25 + 8 + detail[..., None] * .9, 0, 255)
out = land * (1 - sea) + np.clip(bathy * 1.05, 0, 255) * sea
cv2.imwrite(str(Path(__file__).resolve().parent.parent / "data/earth.jpg"), out.astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 82])
