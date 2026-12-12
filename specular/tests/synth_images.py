"""시험용 합성 내피세포 영상 (밀도를 아는 육각 격자)."""
import cv2
import numpy as np


def hex_centers(width, height, spacing, jitter=0.0, seed=0):
    rng = np.random.default_rng(seed)
    pts = []
    row_h = spacing * np.sqrt(3) / 2
    row = 0
    y = spacing / 2
    while y < height:
        x = spacing / 2 + (spacing / 2 if row % 2 else 0)
        while x < width:
            pts.append((x + rng.normal(0, jitter), y + rng.normal(0, jitter)))
            x += spacing
        y += row_h
        row += 1
    return pts


def render(width, height, centers, noise=6.0, seed=0):
    """밝은 세포 + 어두운 경계선 영상."""
    rng = np.random.default_rng(seed)
    img = np.full((height, width), 150, np.uint8)
    subdiv = cv2.Subdiv2D((-50, -50, width + 100, height + 100))
    for p in centers:
        subdiv.insert((float(p[0]), float(p[1])))
    facets, _ = subdiv.getVoronoiFacetList([])
    for facet in facets:
        cv2.polylines(img, [np.round(facet).astype(np.int32)], True, 55, 2, cv2.LINE_AA)
    img = cv2.GaussianBlur(img, (0, 0), 1.0).astype(np.float32)
    img += rng.normal(0, noise, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)
