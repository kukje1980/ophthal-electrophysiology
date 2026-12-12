import math

import numpy as np
import pytest

from specular_app import analysis
from synth_images import hex_centers, render


def test_hex_lattice_gives_exact_area_and_all_hexagons():
    spacing = 20.0
    stats = analysis.compute(hex_centers(400, 400, spacing), um_per_px=1.0).stats
    expected = spacing ** 2 * math.sqrt(3) / 2          # 정육각형 세포 면적
    assert stats.num > 200
    assert stats.ave == pytest.approx(expected, rel=1e-3)
    assert stats.cd == pytest.approx(1e6 / expected, rel=1e-3)
    assert stats.cv == pytest.approx(0, abs=0.1)
    assert stats.hex6 == 100.0


def test_calibration_scales_area_and_density():
    centers = hex_centers(400, 400, 20.0)
    a = analysis.compute(centers, um_per_px=1.0).stats
    b = analysis.compute(centers, um_per_px=2.0).stats
    assert b.ave == pytest.approx(a.ave * 4)
    assert b.cd == pytest.approx(a.cd / 4)
    assert b.cv == pytest.approx(a.cv, abs=1e-6)


def test_uncalibrated_reports_pixels_without_density():
    stats = analysis.compute(hex_centers(300, 300, 20.0), um_per_px=0).stats
    assert stats.calibrated is False
    assert stats.cd is None
    assert stats.ave > 0


def test_square_lattice_has_no_hexagons():
    centers = [(x, y) for x in range(20, 300, 20) for y in range(20, 300, 20)]
    result = analysis.compute(centers, um_per_px=1.0)
    assert result.stats.ave == pytest.approx(400, rel=1e-3)
    assert result.stats.hex6 == 0.0
    assert set(result.sides) == {4}


def test_border_cells_are_excluded():
    centers = hex_centers(200, 200, 20.0)
    result = analysis.compute(centers, um_per_px=1.0)
    assert 0 < result.stats.num < len(centers)
    hull_max = max(result.stats.amax, 0)
    assert hull_max < 20.0 ** 2 * 1.5       # 바깥으로 뻗는 가장자리 세포가 섞이지 않았다


def test_too_few_points_is_empty():
    assert analysis.compute([(1, 1), (5, 5)], 1.0).stats.num == 0
    assert analysis.compute([], 1.0).stats.num == 0


def test_duplicate_points_do_not_break():
    centers = hex_centers(300, 300, 20.0)
    stats = analysis.compute(centers + centers[:30], 1.0).stats
    assert stats.num == analysis.compute(centers, 1.0).stats.num


@pytest.mark.parametrize("spacing,jitter", [(10, 0.7), (14, 1.0), (22, 2.0), (30, 3.0), (40, 4.0), (60, 5.0)])
def test_auto_detection_recovers_density(spacing, jitter):
    centers = hex_centers(480, 640, spacing, jitter, seed=1)
    image = render(480, 640, centers, noise=8)
    truth = analysis.compute(centers, 1.0).stats
    found = analysis.detect_centers(image)
    stats = analysis.compute(found, 1.0).stats
    assert abs(len(found) - len(centers)) <= max(3, 0.03 * len(centers))
    assert stats.cd == pytest.approx(truth.cd, rel=0.03)
    assert stats.hex6 > 90


def test_detection_respects_roi():
    centers = hex_centers(400, 400, 20.0, 1.0, seed=2)
    image = render(400, 400, centers)
    roi = (100, 100, 200, 200)
    found = analysis.detect_centers(image, roi)
    assert found
    assert all(100 <= x <= 300 and 100 <= y <= 300 for x, y in found)


def test_detection_on_blank_image_finds_nothing_usable():
    blank = np.full((300, 300), 128, np.uint8)
    assert analysis.compute(analysis.detect_centers(blank), 1.0).stats.num == 0


def test_overlay_keeps_size_and_is_colour():
    centers = hex_centers(200, 200, 20.0)
    image = render(200, 200, centers)
    result = analysis.compute(centers, 1.0)
    overlay = analysis.render_overlay(image, result, centers, (10, 10, 100, 100))
    assert overlay.shape == (200, 200, 3)
    assert (overlay != np.dstack([image] * 3)).any()
