"""보조 대화상자: 비디오 취득, 장비 통신 모니터, 옵션, KSS 데이터 이관, 환자 이력."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import cv2
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import device, legacy_import
from ..report import fmt
from .common import AppContext, pixmap_from_bgr, warn


# ---- 비디오 취득 -----------------------------------------------------------
class VideoGrabDialog(QDialog):
    """캡처 장치의 실시간 영상을 보여 주고 정지화면 한 장을 취득한다."""

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.setWindowTitle("영상 취득")
        self.resize(900, 720)
        self.ctx = ctx
        self.capture = None
        self.frame = None
        self.frozen = False

        self.view = QLabel("비디오 장치를 여는 중...")
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(640, 480)
        self.view.setStyleSheet("background:#101214; color:#cfd4da;")
        self.spin_device = QSpinBox()
        self.spin_device.setRange(0, 15)
        self.spin_device.setValue(int(ctx.settings["video_device"]))
        self.spin_device.valueChanged.connect(self.open_device)
        self.btn_grab = QPushButton("정지화면 취득")
        self.btn_grab.setObjectName("primary")
        self.btn_grab.clicked.connect(self.toggle_freeze)
        self.btn_use = QPushButton("이 영상 사용")
        self.btn_use.setEnabled(False)
        self.btn_use.clicked.connect(self.accept)
        btn_cancel = QPushButton("취소")
        btn_cancel.clicked.connect(self.reject)

        row = QHBoxLayout()
        row.addWidget(QLabel("비디오 장치 번호"))
        row.addWidget(self.spin_device)
        row.addStretch(1)
        for b in (self.btn_grab, self.btn_use, btn_cancel):
            row.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.view, 1)
        lay.addLayout(row)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        QTimer.singleShot(0, self.open_device)

    def open_device(self) -> None:
        self.release()
        index = self.spin_device.value()
        backend = cv2.CAP_DSHOW if sys.platform.startswith("win") else cv2.CAP_ANY
        capture = cv2.VideoCapture(index, backend)
        if not capture.isOpened():
            capture.release()
            self.view.setText(f"비디오 장치 {index}번을 열 수 없습니다.\n"
                              "캡처 장치가 연결되어 있는지, 장치 번호가 맞는지 확인하십시오.")
            self.btn_grab.setEnabled(False)
            return
        self.capture = capture
        self.frozen = False
        self.btn_grab.setEnabled(True)
        self.btn_grab.setText("정지화면 취득")
        self.btn_use.setEnabled(False)
        self.timer.start(33)

    def tick(self) -> None:
        if self.capture is None or self.frozen:
            return
        ok, frame = self.capture.read()
        if ok and frame is not None:
            self.frame = frame
            self.show_frame()

    def show_frame(self) -> None:
        pix = pixmap_from_bgr(self.frame)
        self.view.setPixmap(pix.scaled(self.view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def toggle_freeze(self) -> None:
        if self.frame is None:
            return
        self.frozen = not self.frozen
        self.btn_grab.setText("다시 촬영" if self.frozen else "정지화면 취득")
        self.btn_use.setEnabled(self.frozen)

    def release(self) -> None:
        self.timer.stop() if hasattr(self, "timer") else None
        if self.capture is not None:
            self.capture.release()
            self.capture = None

    def done(self, code):
        self.release()
        super().done(code)


# ---- 장비 통신 모니터 --------------------------------------------------------
class DeviceMonitorDialog(QDialog):
    """시리얼 포트로 장비와 주고받는 원시 데이터를 보고, 보내고, 기록한다."""

    ENDINGS = {"없음": b"", "CR": b"\r", "LF": b"\n", "CR+LF": b"\r\n"}

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.setWindowTitle("장비 통신")
        self.resize(820, 560)
        self.ctx = ctx
        self.link = device.SerialLink()

        s = ctx.settings
        self.cmb_port = QComboBox()
        self.cmb_port.setEditable(True)
        self.refresh_ports()
        self.cmb_port.setCurrentText(s["serial_port"])
        btn_refresh = QPushButton("포트 새로고침")
        btn_refresh.clicked.connect(self.refresh_ports)
        self.btn_connect = QPushButton("연결")
        self.btn_connect.setObjectName("primary")
        self.btn_connect.clicked.connect(self.toggle)
        self.lbl_state = QLabel("연결 안 됨")
        top = QHBoxLayout()
        top.addWidget(QLabel("통신 포트"))
        top.addWidget(self.cmb_port, 1)
        top.addWidget(btn_refresh)
        top.addWidget(self.btn_connect)
        top.addWidget(self.lbl_state)

        self.lbl_conf = QLabel(
            f"통신 설정: {s['serial_baud']} bps, 패리티 {s['serial_parity']}, "
            f"{s['serial_bytesize']} 비트, 정지 {s['serial_stopbits']}  (옵션에서 변경)")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        self.log.setFont(mono)
        self.log.setPlaceholderText(
            "연결한 뒤 장비를 조작하면 장비가 보내는 데이터가 여기에 표시됩니다.\n"
            "형식: 시각 방향 | 16진 | 문자")

        self.edit_send = QLineEdit()
        self.edit_send.returnPressed.connect(self.send)
        self.cmb_kind = QComboBox()
        self.cmb_kind.addItems(["문자", "16진"])
        self.cmb_end = QComboBox()
        self.cmb_end.addItems(list(self.ENDINGS))
        self.cmb_end.setCurrentText("CR")
        btn_send = QPushButton("보내기")
        btn_send.clicked.connect(self.send)
        send = QHBoxLayout()
        send.addWidget(QLabel("송신"))
        send.addWidget(self.edit_send, 1)
        send.addWidget(self.cmb_kind)
        send.addWidget(QLabel("끝 문자"))
        send.addWidget(self.cmb_end)
        send.addWidget(btn_send)

        btn_save = QPushButton("기록 저장")
        btn_save.clicked.connect(self.save_log)
        btn_clear = QPushButton("기록 지우기")
        btn_clear.clicked.connect(self.log.clear)
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addWidget(btn_save)
        bottom.addWidget(btn_clear)
        bottom.addStretch(1)
        bottom.addWidget(btn_close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.lbl_conf)
        lay.addWidget(self.log, 1)
        lay.addLayout(send)
        lay.addLayout(bottom)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)

    def refresh_ports(self) -> None:
        current = self.cmb_port.currentText()
        self.cmb_port.clear()
        for name, desc in device.available_ports():
            self.cmb_port.addItem(name)
            self.cmb_port.setItemData(self.cmb_port.count() - 1, desc, Qt.ToolTipRole)
        self.cmb_port.setCurrentText(current)

    def toggle(self) -> None:
        if self.link.is_open:
            self.disconnect_port()
            return
        s = self.ctx.settings
        name = self.cmb_port.currentText().strip()
        try:
            self.link.open(name, s["serial_baud"], s["serial_parity"],
                           s["serial_bytesize"], s["serial_stopbits"])
        except device.DeviceError as exc:
            warn(self, str(exc), "통신 오류")
            return
        s["serial_port"] = name
        s.save()
        self.btn_connect.setText("끊기")
        self.lbl_state.setText(f"{name} 연결됨")
        self.timer.start(50)

    def disconnect_port(self) -> None:
        self.timer.stop()
        self.link.close()
        self.btn_connect.setText("연결")
        self.lbl_state.setText("연결 안 됨")

    def poll(self) -> None:
        try:
            data = self.link.read_available()
        except device.DeviceError as exc:
            self.disconnect_port()
            warn(self, str(exc), "통신 오류")
            return
        if data:
            self.log.appendPlainText(device.format_line("수신", data))

    def send(self) -> None:
        text = self.edit_send.text()
        try:
            payload = device.parse_hex(text) if self.cmb_kind.currentText() == "16진" \
                else text.encode("ascii", errors="replace")
            payload += self.ENDINGS[self.cmb_end.currentText()]
            if not payload:
                return
            self.link.write(payload)
        except (ValueError, device.DeviceError) as exc:
            warn(self, str(exc), "통신 오류")
            return
        self.log.appendPlainText(device.format_line("송신", payload))

    def save_log(self) -> None:
        name = f"통신기록_{datetime.now():%Y%m%d_%H%M%S}.txt"
        path, _ = QFileDialog.getSaveFileName(self, "기록 저장", name, "텍스트 (*.txt)")
        if path:
            Path(path).write_text(self.log.toPlainText(), encoding="utf-8")

    def done(self, code):
        self.disconnect_port()
        super().done(code)


# ---- 옵션 ------------------------------------------------------------------
class OptionsDialog(QDialog):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.setWindowTitle("옵션")
        self.ctx = ctx
        s = ctx.settings
        self.edit_hospital = QLineEdit(s["hospital_name"])
        self.edit_examiner = QLineEdit(s["default_examiner"])
        self.spin_video = QSpinBox()
        self.spin_video.setRange(0, 15)
        self.spin_video.setValue(int(s["video_device"]))
        self.cmb_port = QComboBox()
        self.cmb_port.setEditable(True)
        self.cmb_port.addItems([name for name, _ in device.available_ports()])
        self.cmb_port.setCurrentText(s["serial_port"])
        self.cmb_baud = QComboBox()
        self.cmb_baud.addItems(["1200", "2400", "4800", "9600", "19200", "38400", "57600", "115200"])
        self.cmb_baud.setCurrentText(str(s["serial_baud"]))
        self.cmb_parity = QComboBox()
        for code, text in (("E", "짝수 (E)"), ("N", "없음 (N)"), ("O", "홀수 (O)")):
            self.cmb_parity.addItem(text, code)
        self.cmb_parity.setCurrentIndex(max(0, self.cmb_parity.findData(s["serial_parity"])))
        self.cmb_bits = QComboBox()
        self.cmb_bits.addItems(["8", "7"])
        self.cmb_bits.setCurrentText(str(s["serial_bytesize"]))
        self.cmb_stop = QComboBox()
        self.cmb_stop.addItems(["1", "2"])
        self.cmb_stop.setCurrentText(str(s["serial_stopbits"]))
        self.spin_um = QDoubleSpinBox()
        self.spin_um.setDecimals(4)
        self.spin_um.setRange(0, 100)
        self.spin_um.setSpecialValueText("미보정")
        self.spin_um.setValue(float(s["um_per_px"]))
        self.edit_export = QLineEdit(s["export_dir"])
        btn_export = QPushButton("찾아보기")
        btn_export.clicked.connect(self.pick_export)
        export_row = QHBoxLayout()
        export_row.addWidget(self.edit_export, 1)
        export_row.addWidget(btn_export)
        self.chk_overlay = QCheckBox("결과지에 분석 영상 포함")
        self.chk_overlay.setChecked(bool(s["print_overlay"]))

        form = QFormLayout()
        form.addRow("기관명 (결과지 표시)", self.edit_hospital)
        form.addRow("기본 검사자", self.edit_examiner)
        form.addRow("비디오 장치 번호", self.spin_video)
        form.addRow("통신 포트", self.cmb_port)
        form.addRow("통신 속도 (bps)", self.cmb_baud)
        form.addRow("패리티", self.cmb_parity)
        form.addRow("데이터 비트", self.cmb_bits)
        form.addRow("정지 비트", self.cmb_stop)
        form.addRow("영상 보정 (µm / 픽셀)", self.spin_um)
        form.addRow("내보내기 폴더", export_row)
        form.addRow(self.chk_overlay)
        form.addRow("데이터 폴더", QLabel(str(ctx.data_dir)))

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("확인")
        buttons.button(QDialogButtonBox.Cancel).setText("취소")
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

    def pick_export(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "내보내기 폴더", self.edit_export.text())
        if folder:
            self.edit_export.setText(folder)

    def apply(self) -> None:
        s = self.ctx.settings
        s["hospital_name"] = self.edit_hospital.text().strip()
        s["default_examiner"] = self.edit_examiner.text().strip()
        s["video_device"] = self.spin_video.value()
        s["serial_port"] = self.cmb_port.currentText().strip()
        s["serial_baud"] = int(self.cmb_baud.currentText())
        s["serial_parity"] = self.cmb_parity.currentData()
        s["serial_bytesize"] = int(self.cmb_bits.currentText())
        s["serial_stopbits"] = int(self.cmb_stop.currentText())
        s["um_per_px"] = round(self.spin_um.value(), 6)
        s["export_dir"] = self.edit_export.text().strip()
        s["print_overlay"] = self.chk_overlay.isChecked()
        s.save()
        self.accept()


# ---- 기존 KSS 데이터 이관 ---------------------------------------------------
class ImportDialog(QDialog):
    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.setWindowTitle("기존 KSS 데이터 이관")
        self.resize(680, 460)
        self.ctx = ctx
        self.imported = 0
        self.edit_folder = QLineEdit()
        self.edit_folder.setPlaceholderText(r"예: C:\KSS-400")
        btn_folder = QPushButton("찾아보기")
        btn_folder.clicked.connect(self.pick)
        row = QHBoxLayout()
        row.addWidget(self.edit_folder, 1)
        row.addWidget(btn_folder)
        self.edit_password = QLineEdit()
        self.edit_password.setPlaceholderText("DB에 암호가 걸려 있을 때만 입력")
        form = QFormLayout()
        form.addRow("KSS 프로그램 폴더", row)
        form.addRow("DB 암호", self.edit_password)
        note = QLabel(
            "폴더 안의 MDB 데이터베이스(환자·검사 기록)와 영상 파일을 찾아 이 프로그램으로 복사합니다.\n"
            "원본은 바꾸지 않으며, 이미 옮긴 기록은 건너뜁니다. 옮겨 온 검사는 '미분석' 상태로 들어오므로\n"
            "세포 수치(CD·CV·6A)는 이 프로그램에서 다시 분석해야 합니다. 원본 기록 값은 그대로 보존됩니다.")
        note.setWordWrap(True)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.btn_run = QPushButton("이관 시작")
        self.btn_run.setObjectName("primary")
        self.btn_run.clicked.connect(self.run)
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(self.btn_run)
        bottom.addWidget(btn_close)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(self.log, 1)
        lay.addLayout(bottom)

    def pick(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "KSS 프로그램 폴더", self.edit_folder.text())
        if folder:
            self.edit_folder.setText(folder)

    def say(self, text: str) -> None:
        self.log.appendPlainText(text)
        QApplication.processEvents()

    def run(self) -> None:
        folder = Path(self.edit_folder.text().strip())
        if not self.edit_folder.text().strip() or not folder.is_dir():
            warn(self, "KSS 프로그램 폴더를 지정하십시오.")
            return
        self.btn_run.setEnabled(False)
        try:
            total = legacy_import.import_kss_folder(
                self.ctx.db, folder, self.ctx.data_dir, self.edit_password.text(), self.say)
        except legacy_import.LegacyError as exc:
            self.say(f"중단: {exc}")
            return
        finally:
            self.btn_run.setEnabled(True)
        self.imported += total["imported"]
        self.say(f"완료 — DB 파일 {total['files']}개에서 검사 {total['imported']}건 이관, "
                 f"이미 있던 기록 {total['skipped']}건 건너뜀.")
        if total["no_image"]:
            self.say(f"영상 파일을 찾지 못한 검사: {total['no_image']}건 (기록만 이관됨)")
        if total["no_id"]:
            self.say(f"환자 ID가 없어 건너뛴 행: {total['no_id']}건")
        for err in total["errors"]:
            self.say(f"오류 — {err}")


# ---- 환자 이력 ---------------------------------------------------------------
class TrendChart(QWidget):
    """CD · CV · 6A의 시간 경과를 우안(빨강)/좌안(파랑)으로 그린다."""

    SERIES = [("cd", "CD (cells/mm²)", 0), ("cv", "CV (%)", 1), ("hex6", "6A (%)", 1)]
    COLORS = {"R": QColor("#d6336c"), "L": QColor("#1c7ed6")}

    def __init__(self, exams: list[dict]):
        super().__init__()
        self.exams = [e for e in exams if e.get("num")]
        self.setMinimumHeight(240)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#ffffff"))
        dates = sorted({e["exam_date"] for e in self.exams})
        n = len(self.SERIES)
        gap = 18
        w = (self.width() - gap * (n + 1)) / n
        for i, (key, title, digits) in enumerate(self.SERIES):
            box = QRectF(gap + i * (w + gap), 28, w, self.height() - 64)
            p.setBrush(Qt.NoBrush)
            p.setPen(QColor("#212529"))
            p.drawText(QRectF(box.left(), 4, w, 20), Qt.AlignLeft | Qt.AlignVCenter, title)
            p.setPen(QPen(QColor("#ced4da"), 1))
            p.drawRect(box)
            values = [e[key] for e in self.exams if e.get(key) is not None]
            if not values or not dates:
                p.setPen(QColor("#868e96"))
                p.drawText(box, Qt.AlignCenter, "자료 없음")
                continue
            lo, hi = min(values), max(values)
            pad = (hi - lo) * 0.15 or max(abs(hi) * 0.1, 1.0)
            lo, hi = lo - pad, hi + pad
            p.setPen(QColor("#495057"))
            p.drawText(QRectF(box.left() + 3, box.top() + 1, w, 16), Qt.AlignLeft, fmt(hi, digits))
            p.drawText(QRectF(box.left() + 3, box.bottom() - 17, w, 16), Qt.AlignLeft, fmt(lo, digits))
            p.drawText(QRectF(box.left(), box.bottom() + 2, w, 16), Qt.AlignLeft, dates[0])
            if len(dates) > 1:
                p.drawText(QRectF(box.left(), box.bottom() + 2, w, 16), Qt.AlignRight, dates[-1])

            def point(e):
                fx = dates.index(e["exam_date"]) / (len(dates) - 1) if len(dates) > 1 else 0.5
                fy = (e[key] - lo) / (hi - lo)
                return (box.left() + 14 + fx * (box.width() - 28),
                        box.bottom() - 8 - fy * (box.height() - 16))

            for eye, color in self.COLORS.items():
                pts = [point(e) for e in self.exams if e["eye"] == eye and e.get(key) is not None]
                p.setPen(QPen(color, 2))
                for a, b in zip(pts, pts[1:]):
                    p.drawLine(int(a[0]), int(a[1]), int(b[0]), int(b[1]))
                p.setBrush(color)
                for x, y in pts:
                    p.drawEllipse(QRectF(x - 3.5, y - 3.5, 7, 7))
        p.setBrush(Qt.NoBrush)
        for j, (eye, color) in enumerate(self.COLORS.items()):
            p.setPen(color)
            p.drawText(QRectF(self.width() - 150 + j * 70, 4, 70, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       "● 우안(R)" if eye == "R" else "● 좌안(L)")
        p.end()


class HistoryDialog(QDialog):
    COLUMNS = [("exam_date", "검사일"), ("eye", "눈"), ("position", "위치"), ("method", "방법"),
               ("num", "NUM"), ("cd", "CD"), ("cv", "CV"), ("hex6", "6A"), ("pachy", "Pachy")]

    def __init__(self, ctx: AppContext, patient_id: str, parent=None):
        super().__init__(parent)
        patient = ctx.db.get_patient(patient_id) or {}
        self.setWindowTitle(f"환자 이력 — {patient_id} {patient.get('name', '')}")
        self.resize(900, 620)
        exams = ctx.db.patient_history(patient_id)
        table = QTableWidget(len(exams), len(self.COLUMNS))
        table.setHorizontalHeaderLabels([title for _, title in self.COLUMNS])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        digits = {"num": 0, "cd": 0, "cv": 1, "hex6": 1, "pachy": 0}
        for r, exam in enumerate(exams):
            for c, (key, _) in enumerate(self.COLUMNS):
                value = exam.get(key)
                text = fmt(value, digits[key]) if key in digits else str(value or "")
                item = QTableWidgetItem(text)
                if key in digits:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(r, c, item)
        btn = QPushButton("닫기")
        btn.clicked.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(TrendChart(exams))
        lay.addWidget(table, 1)
        lay.addWidget(btn, 0, Qt.AlignRight)
