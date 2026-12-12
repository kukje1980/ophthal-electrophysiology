"""각막내피세포 분석.

세포 중심점들로부터 보로노이 분할을 만들어 세포 하나하나의 면적과 변의 수를 구한다
(센터법). 자동 분석은 영상에서 중심점을 찾아 주는 단계일 뿐이고, 자동·수동 모두
같은 계산 경로를 거친다.

결과 항목
  NUM  분석에 쓰인 세포 수
  CD   세포 밀도 (cells/mm²) = 1,000,000 / AVE
  AVE  평균 세포 면적 (µm²)
  SD   세포 면적 표준편차 (µm²)
  CV   변이계수 (%) = SD / AVE × 100
  MAX / MIN  최대 / 최소 세포 면적 (µm²)
  6A   육각형 세포 비율 (%)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

Point = tuple[float, float]
Roi = tuple[int, int, int, int]  # x, y, w, h


@dataclass
class CellStats:
    num: int = 0
    cd: float | None = None
    ave: float | None = None
    sd: float | None = None
    cv: float | None = None
    amax: float | None = None
    amin: float | None = None
    hex6: float | None = None
    calibrated: bool = False   # False면 면적 단위가 px² 이고 CD는 계산하지 않는다


@dataclass
class AnalysisResult:
    stats: CellStats = field(default_factory=CellStats)
    polygons: list[np.ndarray] = field(default_factory=list)  # 유효 세포의 다각형 (px)
    sides: list[int] = field(default_factory=list)            # 각 유효 세포의 변 수


def _dedupe(centers: list[Point], min_dist: float = 1.0) -> list[Point]:
    seen: set[tuple[int, int]] = set()
    out: list[Point] = []
    for x, y in centers:
        key = (int(round(x / min_dist)), int(round(y / min_dist)))
        if key not in seen:
            seen.add(key)
            out.append((float(x), float(y)))
    return out


def _clean_polygon(poly: np.ndarray, eps: float) -> np.ndarray:
    """거의 겹치는 연속 꼭짓점을 하나로 합친다(퇴화된 보로노이 꼭짓점 정리)."""
    pts = [poly[0]]
    for p in poly[1:]:
        if np.hypot(*(p - pts[-1])) > eps:
            pts.append(p)
    if len(pts) > 1 and np.hypot(*(pts[0] - pts[-1])) <= eps:
        pts.pop()
    return np.array(pts, dtype=np.float32)


def tessellate(centers: list[Point]) -> tuple[list[np.ndarray], list[int]]:
    """중심점들의 보로노이 분할 중, 완전히 둘러싸인(내부) 세포만 돌려준다."""
    pts = _dedupe(centers)
    if len(pts) < 4:
        return [], []
    arr = np.array(pts, dtype=np.float32)
    x0, y0 = arr.min(axis=0) - 10
    x1, y1 = arr.max(axis=0) + 10
    subdiv = cv2.Subdiv2D((int(np.floor(x0)), int(np.floor(y0)),
                           int(np.ceil(x1 - x0)) + 1, int(np.ceil(y1 - y0)) + 1))
    for p in pts:
        subdiv.insert(p)
    facets, _ = subdiv.getVoronoiFacetList([])
    hull = cv2.convexHull(arr)
    span = float(max(x1 - x0, y1 - y0))
    eps = max(span * 1e-4, 0.05)
    polygons, sides = [], []
    for facet in facets:
        poly = _clean_polygon(np.asarray(facet, dtype=np.float32), eps)
        if len(poly) < 3:
            continue
        inside = all(cv2.pointPolygonTest(hull, (float(x), float(y)), False) >= 0
                     for x, y in poly)
        if inside:
            polygons.append(poly)
            sides.append(len(poly))
    return polygons, sides


def compute(centers: list[Point], um_per_px: float = 0.0) -> AnalysisResult:
    polygons, sides = tessellate(centers)
    result = AnalysisResult(polygons=polygons, sides=sides)
    if not polygons:
        return result
    calibrated = um_per_px > 0
    scale = um_per_px ** 2 if calibrated else 1.0
    areas = np.array([abs(cv2.contourArea(p)) for p in polygons], dtype=np.float64) * scale
    ave = float(areas.mean())
    sd = float(areas.std(ddof=1)) if len(areas) > 1 else 0.0
    result.stats = CellStats(
        num=len(areas),
        cd=(1_000_000.0 / ave) if calibrated and ave > 0 else None,
        ave=ave,
        sd=sd,
        cv=(sd / ave * 100.0) if ave > 0 else None,
        amax=float(areas.max()),
        amin=float(areas.min()),
        hex6=float(np.mean(np.array(sides) == 6) * 100.0),
        calibrated=calibrated,
    )
    return result


def to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if image.dtype != np.uint8:
        image = cv2.normalize(image, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    return image


def clamp_roi(roi: Roi | None, shape: tuple[int, ...]) -> Roi:
    h, w = shape[:2]
    if not roi:
        return 0, 0, w, h
    x, y, rw, rh = (int(v) for v in roi)
    x, y = max(0, min(x, w - 1)), max(0, min(y, h - 1))
    rw, rh = max(1, min(rw, w - x)), max(1, min(rh, h - y))
    return x, y, rw, rh


def _local_maxima(dist: np.ndarray, radius: int, floor: float) -> np.ndarray:
    k = 2 * max(1, radius) + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    peaks = (dist >= cv2.dilate(dist, kernel) - 1e-6) & (dist > floor)
    n, _, _, centroids = cv2.connectedComponentsWithStats(peaks.astype(np.uint8), connectivity=8)
    return centroids[1:n]


def _estimate_radius(eq: np.ndarray) -> float:
    """파워 스펙트럼의 고리(세포 간격에 해당하는 주파수)에서 세포 반지름(px)을 어림한다."""
    h, w = eq.shape
    n = min(h, w, 512)
    y0, x0 = (h - n) // 2, (w - n) // 2
    patch = eq[y0:y0 + n, x0:x0 + n].astype(np.float32)
    patch -= cv2.GaussianBlur(patch, (0, 0), n / 8)
    patch *= np.outer(np.hanning(n), np.hanning(n))
    power = np.abs(np.fft.fftshift(np.fft.fft2(patch))) ** 2
    yy, xx = np.indices(power.shape)
    r = np.hypot(yy - n // 2, xx - n // 2).astype(np.int32)
    radial = np.bincount(r.ravel(), power.ravel()) / np.maximum(np.bincount(r.ravel()), 1)
    lo, hi = max(3, n // 150), n // 5          # 세포 간격 5px ~ 150px 범위만 본다
    if hi <= lo + 1:
        return 6.0
    freq = np.arange(len(radial))
    weighted = radial[lo:hi] * freq[lo:hi]      # 고리 둘레만큼 보정한 총 에너지
    spacing = n / float(lo + int(np.argmax(weighted)))
    return float(np.clip(spacing * 0.42, 2.0, 80.0))


def detect_centers(image: np.ndarray, roi: Roi | None = None) -> list[Point]:
    """영상(밝은 세포, 어두운 경계)에서 세포 중심점을 자동으로 찾는다."""
    gray = to_gray(image)
    x, y, w, h = clamp_roi(roi, gray.shape)
    crop = gray[y:y + h, x:x + w]
    if min(crop.shape) < 16:
        return []
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    eq = clahe.apply(crop)

    def interior_distance(radius: float) -> np.ndarray:
        # 세포가 클수록 내부 잡음을 더 눌러야 세포 하나가 여러 조각으로 갈라지지 않는다.
        smooth = cv2.GaussianBlur(eq, (0, 0), max(1.2, radius / 6))
        block = max(int(radius * 6) | 1, 9)
        binary = cv2.adaptiveThreshold(smooth, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                       cv2.THRESH_BINARY, block, 3)
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        binary[[0, -1], :] = 0
        binary[:, [0, -1]] = 0
        dist = cv2.distanceTransform(binary, cv2.DIST_L2, 5)
        return cv2.GaussianBlur(dist, (0, 0), max(1.0, radius / 8))

    # 공간 주파수로 세포 크기를 먼저 어림하고, 그 크기에 맞춘 창으로 검출을 반복해 다듬는다.
    radius = _estimate_radius(cv2.GaussianBlur(eq, (0, 0), 1.2))
    peaks = np.empty((0, 2))
    for _ in range(4):
        dist = interior_distance(radius)
        peaks = _local_maxima(dist, int(round(radius * 0.8)), radius * 0.35)
        if len(peaks) < 4:
            return []
        values = [dist[int(round(cy)), int(round(cx))] for cx, cy in peaks]
        estimate = float(np.median(values))
        if abs(estimate - radius) <= 0.1 * radius:
            break
        radius = estimate
    return [(float(cx) + x, float(cy) + y) for cx, cy in peaks]


SIDE_COLORS = {  # BGR — 변의 수에 따른 경계선 색
    6: (80, 220, 80),
    5: (60, 180, 255),
    7: (255, 160, 60),
}
OTHER_COLOR = (200, 80, 255)


def render_overlay(image: np.ndarray, result: AnalysisResult, centers: list[Point],
                   roi: Roi | None = None, show_cells: bool = True) -> np.ndarray:
    """원본 영상 위에 세포 경계·중심점·분석 영역을 그린 BGR 영상을 만든다."""
    out = image.copy() if image.ndim == 3 else cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if roi:
        x, y, w, h = clamp_roi(roi, out.shape)
        cv2.rectangle(out, (x, y), (x + w - 1, y + h - 1), (0, 255, 255), 1)
    if show_cells:
        for poly, n in zip(result.polygons, result.sides):
            color = SIDE_COLORS.get(n, OTHER_COLOR)
            cv2.polylines(out, [np.round(poly).astype(np.int32)], True, color, 1, cv2.LINE_AA)
        for cx, cy in centers:
            cv2.circle(out, (int(round(cx)), int(round(cy))), 2, (0, 0, 255), -1, cv2.LINE_AA)
    return out
