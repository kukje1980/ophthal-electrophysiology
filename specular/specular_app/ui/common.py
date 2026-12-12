"""화면 공통: 실행 컨텍스트(설정·DB·데이터 폴더)와 작은 도우미들."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QMessageBox, QWidget

from .. import APP_NAME, analysis, images, report
from ..backup import DB_NAME
from ..db import Database
from ..settings import Settings, data_dir as default_data_dir

POSITIONS = ["중심", "12시", "2시", "10시", "6시"]
METHODS = ["미분석", "자동", "수동"]


class AppContext:
    def __init__(self, base: Path | None = None):
        self.data_dir = Path(base) if base else default_data_dir()
        (self.data_dir / "images").mkdir(parents=True, exist_ok=True)
        self.settings = Settings(self.data_dir / "settings.json")
        self.db = Database(self.data_dir / DB_NAME)

    def abspath(self, relative: str) -> Path | None:
        return (self.data_dir / relative) if relative else None

    def close_db(self) -> None:
        self.db.close()

    def reopen(self) -> None:
        self.settings = Settings(self.data_dir / "settings.json")
        self.db = Database(self.data_dir / DB_NAME)

    def checkpoint(self) -> None:
        self.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def info(parent: QWidget, text: str, title: str = APP_NAME) -> None:
    QMessageBox.information(parent, title, text)


def warn(parent: QWidget, text: str, title: str = "확인") -> None:
    QMessageBox.warning(parent, title, text)


def ask(parent: QWidget, text: str, title: str = "확인") -> bool:
    return QMessageBox.question(parent, title, text,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


def pixmap_from_bgr(image: np.ndarray) -> QPixmap:
    return QPixmap.fromImage(report.bgr_to_qimage(image))


def exam_centers(exam: dict) -> list[tuple[float, float]]:
    try:
        return [(float(x), float(y)) for x, y in json.loads(exam.get("centers_json") or "[]")]
    except (ValueError, TypeError):
        return []


def exam_roi(exam: dict):
    try:
        roi = json.loads(exam.get("roi_json") or "null")
    except ValueError:
        return None
    return tuple(int(v) for v in roi) if roi and len(roi) == 4 else None


def exam_images(ctx: AppContext, exam: dict) -> tuple[QImage | None, QImage | None]:
    """결과지용 (촬영 영상, 분석 영상). 영상이 없거나 미분석이면 해당 항목은 None."""
    path = ctx.abspath(exam.get("image_path", ""))
    bgr = images.load_image(path) if path else None
    if bgr is None:
        return None, None
    centers = exam_centers(exam)
    overlay = None
    if centers:
        result = analysis.compute(centers, exam.get("um_per_px") or 0)
        overlay = report.bgr_to_qimage(analysis.render_overlay(bgr, result, centers, exam_roi(exam)))
    return report.bgr_to_qimage(bgr), overlay
