"""검사 결과지: 인쇄, PDF, JPG, 텍스트 내보내기."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen

from . import APP_NAME

EYE_NAMES = {"R": "우안 (R)", "L": "좌안 (L)"}


def bgr_to_qimage(image: np.ndarray) -> QImage:
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, w * 3, QImage.Format_RGB888).copy()


def fmt(value, digits: int = 0, suffix: str = "") -> str:
    if value is None or value == "":
        return "—"
    return f"{float(value):,.{digits}f}{suffix}"


def result_rows(exam: dict) -> list[tuple[str, str, str]]:
    """(항목, 값, 단위·설명) 목록."""
    calibrated = (exam.get("um_per_px") or 0) > 0
    unit = "µm²" if calibrated else "px² (미보정)"
    return [
        ("NUM", fmt(exam.get("num")), "분석 세포 수"),
        ("CD", fmt(exam.get("cd")), "세포 밀도 (cells/mm²)"),
        ("AVE", fmt(exam.get("ave"), 1), f"평균 세포 면적 ({unit})"),
        ("SD", fmt(exam.get("sd"), 1), f"표준편차 ({unit})"),
        ("CV", fmt(exam.get("cv"), 1), "변이계수 (%)"),
        ("MAX", fmt(exam.get("amax"), 1), f"최대 면적 ({unit})"),
        ("MIN", fmt(exam.get("amin"), 1), f"최소 면적 ({unit})"),
        ("6A", fmt(exam.get("hex6"), 1), "육각형 세포 비율 (%)"),
        ("Pachy", fmt(exam.get("pachy")), "각막두께 (µm)"),
    ]


def export_text(exam: dict, hospital: str = "") -> str:
    lines = [APP_NAME + " 결과"]
    if hospital:
        lines.append(f"기관명\t{hospital}")
    lines += [
        f"환자 ID\t{exam.get('patient_id', '')}",
        f"이름\t{exam.get('name', '')}",
        f"성별\t{exam.get('sex', '')}",
        f"나이\t{exam.get('age') if exam.get('age') is not None else ''}",
        f"검사일\t{exam.get('exam_date', '')} {exam.get('exam_time', '')}".rstrip(),
        f"검사자\t{exam.get('examiner', '')}",
        f"눈\t{exam.get('eye', '')}",
        f"위치\t{exam.get('position', '')}",
        f"분석 방법\t{exam.get('method', '')}",
        f"코멘트\t{exam.get('comments', '')}",
        "",
    ]
    lines += [f"{name}\t{value}\t{desc}" for name, value, desc in result_rows(exam)]
    return "\r\n".join(lines) + "\r\n"


def paint_report(painter: QPainter, page: QRectF, exam: dict, hospital: str,
                 image: QImage | None, overlay: QImage | None) -> None:
    """주어진 영역(page)에 결과지 한 장을 그린다. 장치 해상도와 무관하게 비율로 배치한다."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    u = page.height() / 1000.0            # 페이지 높이의 1/1000 을 단위로 사용
    x0, y, w = page.left(), page.top(), page.width()

    def font(size: float, bold: bool = False) -> QFont:
        f = QFont(painter.font())
        f.setPixelSize(max(6, int(size * u)))
        f.setBold(bold)
        return f

    painter.setPen(QColor("#111111"))
    painter.setFont(font(26, True))
    painter.drawText(QRectF(x0, y, w, 40 * u), Qt.AlignLeft | Qt.AlignVCenter, "각막내피세포 검사 결과")
    painter.setFont(font(15))
    painter.drawText(QRectF(x0, y, w, 40 * u), Qt.AlignRight | Qt.AlignVCenter, hospital)
    y += 46 * u
    painter.setPen(QPen(QColor("#111111"), 2 * u))
    painter.drawLine(int(x0), int(y), int(x0 + w), int(y))
    y += 12 * u

    age = exam.get("age")
    info = [
        ("환자 ID", exam.get("patient_id", "")), ("이름", exam.get("name", "")),
        ("성별 / 나이", f"{exam.get('sex', '') or '—'} / {age if age is not None else '—'}"),
        ("검사일", f"{exam.get('exam_date', '')} {exam.get('exam_time', '')}".strip()),
        ("눈 / 위치", f"{EYE_NAMES.get(exam.get('eye', ''), '—')} / {exam.get('position', '')}"),
        ("검사자", exam.get("examiner", "")),
        ("분석 방법", exam.get("method", "")),
        ("코멘트", exam.get("comments", "")),
    ]
    col_w, row_h = w / 2, 24 * u
    for i, (label, value) in enumerate(info):
        cx, cy = x0 + (i % 2) * col_w, y + (i // 2) * row_h
        painter.setFont(font(14, True))
        painter.setPen(QColor("#444444"))
        painter.drawText(QRectF(cx, cy, 95 * u, row_h), Qt.AlignLeft | Qt.AlignVCenter, label)
        painter.setFont(font(15))
        painter.setPen(QColor("#111111"))
        painter.drawText(QRectF(cx + 98 * u, cy, col_w - 104 * u, row_h),
                         Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine, str(value))
    y += ((len(info) + 1) // 2) * row_h + 14 * u

    # 영상: 원본 / 분석 결과
    img_h = 430 * u
    shown = [(image, "촬영 영상"), (overlay, "분석 영상")]
    shown = [(im, title) for im, title in shown if im is not None and not im.isNull()]
    if shown:
        gap = 14 * u
        box_w = (w - gap * (len(shown) - 1)) / len(shown)
        for i, (im, title) in enumerate(shown):
            bx = x0 + i * (box_w + gap)
            painter.setFont(font(13, True))
            painter.setPen(QColor("#444444"))
            painter.drawText(QRectF(bx, y, box_w, 20 * u), Qt.AlignLeft | Qt.AlignVCenter, title)
            area = QRectF(bx, y + 22 * u, box_w, img_h - 22 * u)
            painter.fillRect(area, QColor("#000000"))
            scaled = im.size().scaled(area.size().toSize(), Qt.KeepAspectRatio)
            target = QRectF(area.center().x() - scaled.width() / 2,
                            area.center().y() - scaled.height() / 2,
                            scaled.width(), scaled.height())
            painter.drawImage(target, im)
        y += img_h + 16 * u

    # 결과 표
    rows = result_rows(exam)
    row_h = 27 * u
    name_w, value_w = 90 * u, 170 * u
    painter.setPen(QPen(QColor("#888888"), 1 * u))
    for i, (name, value, desc) in enumerate(rows):
        ry = y + i * row_h
        if i % 2 == 0:
            painter.fillRect(QRectF(x0, ry, w, row_h), QColor("#f1f3f5"))
        painter.setPen(QColor("#111111"))
        painter.setFont(font(16, True))
        painter.drawText(QRectF(x0 + 8 * u, ry, name_w, row_h), Qt.AlignLeft | Qt.AlignVCenter, name)
        painter.drawText(QRectF(x0 + name_w, ry, value_w, row_h), Qt.AlignRight | Qt.AlignVCenter, value)
        painter.setFont(font(14))
        painter.setPen(QColor("#444444"))
        painter.drawText(QRectF(x0 + name_w + value_w + 20 * u, ry, w - name_w - value_w - 20 * u, row_h),
                         Qt.AlignLeft | Qt.AlignVCenter, desc)
    y += len(rows) * row_h + 10 * u
    painter.setFont(font(11))
    painter.setPen(QColor("#666666"))
    painter.drawText(QRectF(x0, page.bottom() - 20 * u, w, 20 * u), Qt.AlignLeft | Qt.AlignVCenter,
                     "경계선 색: 초록 6각형 · 주황 5각형 · 파랑 7각형 · 보라 그 외")
    painter.drawText(QRectF(x0, page.bottom() - 20 * u, w, 20 * u), Qt.AlignRight | Qt.AlignVCenter,
                     APP_NAME)
    painter.restore()


def render_image(exam: dict, hospital: str, image: QImage | None, overlay: QImage | None,
                 width: int = 1240) -> QImage:
    """결과지를 A4 비율의 영상으로 그린다 (JPG 내보내기용)."""
    height = int(width * 297 / 210)
    canvas = QImage(width, height, QImage.Format_RGB32)
    canvas.fill(QColor("#ffffff"))
    painter = QPainter(canvas)
    margin = width * 0.06
    paint_report(painter, QRectF(margin, margin, width - 2 * margin, height - 2 * margin),
                 exam, hospital, image, overlay)
    painter.end()
    return canvas


def write_pdf(path: Path | str, pages: list[tuple[dict, QImage | None, QImage | None]],
              hospital: str) -> None:
    writer = QPdfWriter(str(path))
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait,
                                     QMarginsF(15, 15, 15, 15), QPageLayout.Millimeter))
    writer.setResolution(200)
    writer.setTitle("각막내피세포 검사 결과")
    painter = QPainter(writer)
    try:
        for i, (exam, image, overlay) in enumerate(pages):
            if i:
                writer.newPage()
            rect = QRectF(0, 0, painter.device().width(), painter.device().height())
            paint_report(painter, rect, exam, hospital, image, overlay)
    finally:
        painter.end()
