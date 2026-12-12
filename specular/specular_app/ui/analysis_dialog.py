"""세포 분석 화면: 자동 검출, 중심점 수동 편집, 분석 영역 지정, 길이 보정."""
from __future__ import annotations

import json
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QDoubleSpinBox, QFormLayout, QGraphicsPixmapItem,
    QGraphicsScene, QGraphicsView, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QPushButton,
    QRadioButton, QVBoxLayout,
)

from .. import analysis, images
from ..report import fmt
from .common import AppContext, ask, exam_centers, exam_roi, pixmap_from_bgr, warn


class ImageView(QGraphicsView):
    clicked = Signal(QPointF, bool)          # 영상 좌표, 오른쪽 버튼 여부
    dragged = Signal(QRectF)                 # 드래그한 사각형 (영상 좌표)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.scene().addItem(self.item)
        self.setBackgroundBrush(QColor("#101214"))
        self.setRenderHint(QPainter.SmoothPixmapTransform, False)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.drag_mode = False
        self._press = None
        self._band = None
        self._fitted = False

    def set_pixmap(self, pixmap) -> None:
        self.item.setPixmap(pixmap)
        self.scene().setSceneRect(QRectF(pixmap.rect()))
        if not self._fitted:
            self.fit()

    def fit(self) -> None:
        if not self.item.pixmap().isNull():
            self.fitInView(self.item, Qt.KeepAspectRatio)
            self._fitted = True

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def wheelEvent(self, event):
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        scale = self.transform().m11() * factor
        if 0.05 < scale < 40:
            self.scale(factor, factor)

    def mousePressEvent(self, event):
        pos = self.mapToScene(event.position().toPoint())
        if self.drag_mode and event.button() == Qt.LeftButton:
            self._press = pos
            self._band = self.scene().addRect(QRectF(pos, pos), QPen(QColor("#ffe600"), 0))
        elif event.button() in (Qt.LeftButton, Qt.RightButton):
            self.clicked.emit(pos, event.button() == Qt.RightButton)

    def mouseMoveEvent(self, event):
        if self._band is not None:
            pos = self.mapToScene(event.position().toPoint())
            self._band.setRect(QRectF(self._press, pos).normalized())

    def mouseReleaseEvent(self, event):
        if self._band is not None:
            rect = self._band.rect()
            self.scene().removeItem(self._band)
            self._band = None
            self.dragged.emit(rect)


class AnalysisDialog(QDialog):
    def __init__(self, ctx: AppContext, exam_id: int, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.exam = ctx.db.get_exam(exam_id)
        self.setWindowTitle(
            f"세포 분석 — {self.exam['patient_id']} {self.exam['name']} "
            f"({self.exam['exam_date']} {self.exam['eye']} {self.exam['position']})")
        self.resize(1180, 780)
        path = ctx.abspath(self.exam["image_path"])
        self.image = images.load_image(path) if path else None
        self.centers = exam_centers(self.exam)
        self.roi = exam_roi(self.exam)
        self.um_per_px = float(self.exam["um_per_px"] or ctx.settings["um_per_px"] or 0)
        self.method = self.exam["method"] if self.centers else "미분석"
        self.undo_stack: list[list[tuple[float, float]]] = []
        self.calib_points: list[QPointF] = []
        self.dirty = False
        self.result = analysis.AnalysisResult()
        self._build()
        if self.image is not None:
            self.refresh()

    # ---- 화면 구성 --------------------------------------------------------
    def _build(self) -> None:
        self.view = ImageView()
        self.view.clicked.connect(self.on_click)
        self.view.dragged.connect(self.on_drag)

        side = QVBoxLayout()
        mode_box = QGroupBox("마우스 동작")
        mode_lay = QVBoxLayout(mode_box)
        self.mode_group = QButtonGroup(self)
        for i, text in enumerate(["세포 중심 편집 (왼쪽: 추가 / 오른쪽: 삭제)",
                                  "분석 영역 지정 (끌어서 사각형)",
                                  "길이 보정 (두 점 찍기)"]):
            radio = QRadioButton(text)
            radio.setChecked(i == 0)
            self.mode_group.addButton(radio, i)
            mode_lay.addWidget(radio)
        self.mode_group.idToggled.connect(self.on_mode)
        side.addWidget(mode_box)

        act_box = QGroupBox("분석")
        act_lay = QVBoxLayout(act_box)
        self.btn_auto = QPushButton("자동 분석")
        self.btn_auto.setObjectName("primary")
        self.btn_auto.clicked.connect(self.auto_detect)
        self.btn_undo = QPushButton("되돌리기")
        self.btn_undo.clicked.connect(self.undo)
        self.btn_clear = QPushButton("전체 지우기")
        self.btn_clear.clicked.connect(self.clear_all)
        self.btn_roi_clear = QPushButton("분석 영역 해제")
        self.btn_roi_clear.clicked.connect(self.clear_roi)
        self.chk_cells = QCheckBox("세포 경계 표시")
        self.chk_cells.setChecked(True)
        self.chk_cells.toggled.connect(self.refresh)
        btn_fit = QPushButton("화면에 맞춤")
        btn_fit.clicked.connect(self.view.fit)
        for w in (self.btn_auto, self.btn_undo, self.btn_clear, self.btn_roi_clear,
                  self.chk_cells, btn_fit):
            act_lay.addWidget(w)
        side.addWidget(act_box)

        cal_box = QGroupBox("보정")
        cal_lay = QFormLayout(cal_box)
        self.spin_um = QDoubleSpinBox()
        self.spin_um.setDecimals(4)
        self.spin_um.setRange(0, 100)
        self.spin_um.setSingleStep(0.01)
        self.spin_um.setSpecialValueText("미보정")
        self.spin_um.setValue(self.um_per_px)
        self.spin_um.valueChanged.connect(self.on_um_changed)
        cal_lay.addRow("µm / 픽셀", self.spin_um)
        side.addWidget(cal_box)

        res_box = QGroupBox("분석 결과")
        res_lay = QFormLayout(res_box)
        big = QFont(self.font())
        big.setPointSize(big.pointSize() + 3)
        big.setBold(True)
        self.labels: dict[str, QLabel] = {}
        for key, title in [("num", "NUM  세포 수"), ("cd", "CD  밀도 (cells/mm²)"),
                           ("ave", "AVE  평균 면적"), ("sd", "SD  표준편차"),
                           ("cv", "CV  변이계수 (%)"), ("amax", "MAX  최대 면적"),
                           ("amin", "MIN  최소 면적"), ("hex6", "6A  육각형 (%)")]:
            label = QLabel("—")
            label.setFont(big)
            label.setAlignment(Qt.AlignRight)
            self.labels[key] = label
            res_lay.addRow(title, label)
        self.lbl_unit = QLabel()
        self.lbl_unit.setWordWrap(True)
        res_lay.addRow(self.lbl_unit)
        self.lbl_method = QLabel()
        res_lay.addRow("분석 방법", self.lbl_method)
        side.addWidget(res_box)
        side.addStretch(1)

        self.btn_save = QPushButton("저장")
        self.btn_save.setObjectName("primary")
        self.btn_save.clicked.connect(self.save)
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addWidget(self.btn_save)
        row.addWidget(btn_close)
        side.addLayout(row)

        lay = QHBoxLayout(self)
        if self.image is None:
            missing = QLabel("영상 파일이 없습니다.\n이 검사는 분석할 수 없습니다.")
            missing.setAlignment(Qt.AlignCenter)
            lay.addWidget(missing, 1)
            for w in (mode_box, act_box, cal_box):
                w.setEnabled(False)
            self.btn_save.setEnabled(False)
        else:
            lay.addWidget(self.view, 1)
        holder = QVBoxLayout()
        holder.addLayout(side)
        lay.addLayout(holder)

    # ---- 상태 변경 ---------------------------------------------------------
    def push_undo(self) -> None:
        self.undo_stack.append(list(self.centers))
        del self.undo_stack[:-50]

    def refresh(self) -> None:
        self.result = analysis.compute(self.centers, self.um_per_px)
        overlay = analysis.render_overlay(self.image, self.result, self.centers, self.roi,
                                          self.chk_cells.isChecked())
        self.view.set_pixmap(pixmap_from_bgr(overlay))
        s = self.result.stats
        digits = {"num": 0, "cd": 0, "ave": 1, "sd": 1, "cv": 1, "amax": 1, "amin": 1, "hex6": 1}
        for key, label in self.labels.items():
            value = getattr(s, key) if s.num else None
            label.setText(fmt(value, digits[key]))
        if self.um_per_px > 0:
            self.lbl_unit.setText("면적 단위: µm²")
        else:
            self.lbl_unit.setText("⚠ 미보정 — 면적은 픽셀² 단위이며 CD는 계산되지 않습니다.\n"
                                  "µm/픽셀 값을 입력하거나 '길이 보정'을 하십시오.")
        self.lbl_method.setText(self.method if s.num else "미분석")
        self.btn_undo.setEnabled(bool(self.undo_stack))

    def on_mode(self, mode_id: int, checked: bool) -> None:
        if checked:
            self.view.drag_mode = mode_id == 1
            self.calib_points.clear()

    def on_um_changed(self, value: float) -> None:
        self.um_per_px = float(value)
        self.dirty = True
        self.refresh()

    def on_click(self, pos: QPointF, right: bool) -> None:
        h, w = self.image.shape[:2]
        if not (0 <= pos.x() < w and 0 <= pos.y() < h):
            return
        mode = self.mode_group.checkedId()
        if mode == 2:
            self.calib_click(pos)
            return
        if mode != 0:
            return
        if right:
            if not self.centers:
                return
            nearest = min(range(len(self.centers)),
                          key=lambda i: math.hypot(self.centers[i][0] - pos.x(),
                                                   self.centers[i][1] - pos.y()))
            reach = 12 / max(self.view.transform().m11(), 1e-6)   # 화면상 12픽셀 이내
            cx, cy = self.centers[nearest]
            if math.hypot(cx - pos.x(), cy - pos.y()) > reach:
                return
            self.push_undo()
            del self.centers[nearest]
        else:
            self.push_undo()
            self.centers.append((pos.x(), pos.y()))
        self.method = "수동"
        self.dirty = True
        self.refresh()

    def on_drag(self, rect: QRectF) -> None:
        if rect.width() < 16 or rect.height() < 16:
            return
        self.roi = analysis.clamp_roi(
            (round(rect.x()), round(rect.y()), round(rect.width()), round(rect.height())),
            self.image.shape)
        self.dirty = True
        self.refresh()

    def clear_roi(self) -> None:
        self.roi = None
        self.dirty = True
        self.refresh()

    def calib_click(self, pos: QPointF) -> None:
        self.calib_points.append(pos)
        if len(self.calib_points) < 2:
            return
        a, b = self.calib_points
        self.calib_points = []
        pixels = math.hypot(a.x() - b.x(), a.y() - b.y())
        if pixels < 5:
            warn(self, "두 점이 너무 가깝습니다. 다시 찍으십시오.")
            return
        length, ok = QInputDialog.getDouble(
            self, "길이 보정", f"두 점 사이 거리: {pixels:.1f} 픽셀\n실제 길이 (µm)를 입력하십시오.",
            100.0, 0.1, 100000.0, 2)
        if not ok:
            return
        self.spin_um.setValue(length / pixels)
        if ask(self, f"보정값 {length / pixels:.4f} µm/픽셀을 앞으로의 검사에도 기본값으로 쓰시겠습니까?"):
            self.ctx.settings["um_per_px"] = round(length / pixels, 6)
            self.ctx.settings.save()

    def auto_detect(self) -> None:
        if self.centers and not ask(self, "현재 표시된 세포 중심을 지우고 자동 분석을 다시 하시겠습니까?"):
            return
        found = analysis.detect_centers(self.image, self.roi)
        if len(found) < 4:
            warn(self, "세포를 찾지 못했습니다.\n분석 영역을 다시 지정하거나 수동으로 중심을 찍으십시오.",
                 "분석할 수 없습니다")
            return
        self.push_undo()
        self.centers = found
        self.method = "자동"
        self.dirty = True
        self.refresh()

    def undo(self) -> None:
        if self.undo_stack:
            self.centers = self.undo_stack.pop()
            self.method = "수동" if self.centers else "미분석"
            self.dirty = True
            self.refresh()

    def clear_all(self) -> None:
        if self.centers and ask(self, "세포 중심을 모두 지우시겠습니까?", "전체 지우기"):
            self.push_undo()
            self.centers = []
            self.method = "미분석"
            self.dirty = True
            self.refresh()

    # ---- 저장 / 닫기 ------------------------------------------------------
    def save(self) -> bool:
        s = self.result.stats
        analysed = s.num > 0
        if self.exam["method"] != "미분석" and analysed and self.dirty:
            if not ask(self, "저장된 분석 결과를 새 결과로 바꾸시겠습니까?", "결과 바꾸기"):
                return False
        self.ctx.db.update_exam(
            self.exam["id"],
            method=self.method if analysed else "미분석",
            um_per_px=self.um_per_px,
            roi_json=json.dumps(list(self.roi)) if self.roi else "",
            centers_json=json.dumps([[round(x, 2), round(y, 2)] for x, y in self.centers]),
            num=s.num if analysed else None,
            cd=s.cd if analysed else None, ave=s.ave if analysed else None,
            sd=s.sd if analysed else None, cv=s.cv if analysed else None,
            amax=s.amax if analysed else None, amin=s.amin if analysed else None,
            hex6=s.hex6 if analysed else None)
        self.exam = self.ctx.db.get_exam(self.exam["id"])
        self.dirty = False
        self.accept()
        return True

    def closeEvent(self, event):
        if self.dirty and self.image is not None and not ask(
                self, "저장하지 않은 변경 내용이 있습니다. 저장하지 않고 닫으시겠습니까?"):
            event.ignore()
            return
        event.accept()

    def reject(self):
        self.close()
