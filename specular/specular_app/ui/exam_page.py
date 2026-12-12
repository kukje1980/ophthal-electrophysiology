"""검사 화면: 환자 정보 입력, 영상 취득/불러오기, 저장."""
from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from .. import images
from .analysis_dialog import AnalysisDialog
from .common import POSITIONS, AppContext, ask, pixmap_from_bgr, warn
from .dialogs import VideoGrabDialog


def parse_birth(text: str) -> date | None:
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) != 8:
        return None
    try:
        return datetime.strptime(digits, "%Y%m%d").date()
    except ValueError:
        return None


def age_on(birth: date, day: date) -> int:
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


class ExamPage(QWidget):
    saved = Signal()

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.image = None          # 취득한 영상 (BGR)
        self.source_file = None    # 불러온 원본 파일 경로
        self.source = ""
        self._build()
        self.reload_recent()

    def _build(self) -> None:
        self.edit_id = QLineEdit()
        self.edit_id.setPlaceholderText("환자 ID 입력 후 Enter")
        self.edit_id.editingFinished.connect(self.lookup)
        self.edit_name = QLineEdit()
        self.cmb_sex = QComboBox()
        self.cmb_sex.addItems(["", "남", "여"])
        self.edit_birth = QLineEdit()
        self.edit_birth.setPlaceholderText("YYYY-MM-DD (선택)")
        self.edit_birth.editingFinished.connect(self.birth_changed)
        self.spin_age = QSpinBox()
        self.spin_age.setRange(0, 130)
        self.spin_age.setSpecialValueText("미입력")
        self.edit_examiner = QLineEdit(self.ctx.settings["default_examiner"])
        self.edit_comments = QLineEdit()
        patient_box = QGroupBox("환자 정보")
        form = QFormLayout(patient_box)
        form.addRow("환자 ID *", self.edit_id)
        form.addRow("이름", self.edit_name)
        form.addRow("성별", self.cmb_sex)
        form.addRow("생년월일", self.edit_birth)
        form.addRow("나이", self.spin_age)
        form.addRow("검사자", self.edit_examiner)
        form.addRow("코멘트", self.edit_comments)

        self.eye_group = QButtonGroup(self)
        self.radio_r = QRadioButton("우안 (R)")
        self.radio_l = QRadioButton("좌안 (L)")
        self.eye_group.addButton(self.radio_r)
        self.eye_group.addButton(self.radio_l)
        eye_row = QHBoxLayout()
        eye_row.addWidget(self.radio_r)
        eye_row.addWidget(self.radio_l)
        eye_row.addStretch(1)
        self.cmb_position = QComboBox()
        self.cmb_position.addItems(POSITIONS)
        self.spin_pachy = QSpinBox()
        self.spin_pachy.setRange(0, 1500)
        self.spin_pachy.setSpecialValueText("미측정")
        self.spin_pachy.setSuffix(" µm")
        exam_box = QGroupBox("검사")
        exam_form = QFormLayout(exam_box)
        exam_form.addRow("눈 *", eye_row)
        exam_form.addRow("촬영 위치", self.cmb_position)
        exam_form.addRow("각막두께 (Pachy)", self.spin_pachy)

        btn_grab = QPushButton("영상 취득 (비디오)")
        btn_grab.clicked.connect(self.grab)
        btn_load = QPushButton("영상 불러오기 (파일)")
        btn_load.clicked.connect(self.load)
        image_box = QGroupBox("영상")
        image_lay = QVBoxLayout(image_box)
        image_lay.addWidget(btn_grab)
        image_lay.addWidget(btn_load)
        self.lbl_source = QLabel("영상 없음")
        self.lbl_source.setWordWrap(True)
        image_lay.addWidget(self.lbl_source)

        btn_analyse = QPushButton("저장 후 분석")
        btn_analyse.setObjectName("primary")
        btn_analyse.clicked.connect(lambda: self.save(analyse=True))
        btn_save = QPushButton("저장")
        btn_save.clicked.connect(lambda: self.save(analyse=False))
        btn_new = QPushButton("새 환자")
        btn_new.clicked.connect(self.clear)
        actions = QHBoxLayout()
        for b in (btn_analyse, btn_save, btn_new):
            actions.addWidget(b)

        left = QVBoxLayout()
        for box in (patient_box, exam_box, image_box):
            left.addWidget(box)
        left.addLayout(actions)
        left.addStretch(1)
        left_holder = QWidget()
        left_holder.setLayout(left)
        left_holder.setFixedWidth(360)

        self.preview = QLabel("영상을 취득하거나 불러오십시오.")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(420, 320)
        self.preview.setStyleSheet("background:#101214; color:#adb5bd;")

        self.recent = QTableWidget(0, 5)
        self.recent.setHorizontalHeaderLabels(["환자 ID", "이름", "성별", "최근 검사", "검사 수"])
        self.recent.setEditTriggers(QTableWidget.NoEditTriggers)
        self.recent.setSelectionBehavior(QTableWidget.SelectRows)
        self.recent.verticalHeader().setVisible(False)
        self.recent.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.recent.setMaximumHeight(190)
        self.recent.cellClicked.connect(self.pick_recent)
        recent_box = QGroupBox("최근 환자 목록")
        recent_lay = QVBoxLayout(recent_box)
        recent_lay.addWidget(self.recent)

        right = QVBoxLayout()
        right.addWidget(self.preview, 1)
        right.addWidget(recent_box)
        lay = QHBoxLayout(self)
        lay.addWidget(left_holder)
        lay.addLayout(right, 1)

    # ---- 환자 ------------------------------------------------------------
    def reload_recent(self) -> None:
        rows = self.ctx.db.recent_patients(50)
        self.recent.setRowCount(len(rows))
        for r, p in enumerate(rows):
            for c, text in enumerate([p["patient_id"], p["name"], p["sex"],
                                      p["last_exam"] or "", str(p["exam_count"])]):
                self.recent.setItem(r, c, QTableWidgetItem(text))

    def pick_recent(self, row: int, _col: int) -> None:
        self.edit_id.setText(self.recent.item(row, 0).text())
        self.lookup()

    def lookup(self) -> None:
        patient = self.ctx.db.get_patient(self.edit_id.text().strip())
        if not patient:
            return
        self.edit_name.setText(patient["name"])
        self.cmb_sex.setCurrentText(patient["sex"])
        self.edit_birth.setText(patient["birth_date"])
        self.birth_changed()

    def birth_changed(self) -> None:
        birth = parse_birth(self.edit_birth.text())
        if birth:
            self.edit_birth.setText(birth.isoformat())
            self.spin_age.setValue(max(0, age_on(birth, date.today())))

    def clear(self) -> None:
        for edit in (self.edit_id, self.edit_name, self.edit_birth, self.edit_comments):
            edit.clear()
        self.cmb_sex.setCurrentIndex(0)
        self.spin_age.setValue(0)
        self.clear_exam()
        self.edit_id.setFocus()

    def clear_exam(self) -> None:
        self.eye_group.setExclusive(False)
        self.radio_r.setChecked(False)
        self.radio_l.setChecked(False)
        self.eye_group.setExclusive(True)
        self.cmb_position.setCurrentIndex(0)
        self.spin_pachy.setValue(0)
        self.image = None
        self.source_file = None
        self.source = ""
        self.preview.clear()
        self.preview.setText("영상을 취득하거나 불러오십시오.")
        self.lbl_source.setText("영상 없음")

    # ---- 영상 ------------------------------------------------------------
    def set_image(self, image, source: str, label: str, source_file=None) -> None:
        self.image, self.source, self.source_file = image, source, source_file
        self.lbl_source.setText(label)
        self.show_preview()

    def show_preview(self) -> None:
        if self.image is not None:
            pix = pixmap_from_bgr(self.image)
            self.preview.setPixmap(pix.scaled(self.preview.size(), Qt.KeepAspectRatio,
                                              Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.show_preview()

    def grab(self) -> None:
        dialog = VideoGrabDialog(self.ctx, self)
        if dialog.exec() and dialog.frame is not None:
            h, w = dialog.frame.shape[:2]
            self.set_image(dialog.frame.copy(), "취득", f"비디오 취득 영상 ({w}×{h})")

    def load(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "영상 불러오기", "", images.IMAGE_FILTER)
        if not path:
            return
        image = images.load_image(path)
        if image is None:
            warn(self, "영상 파일을 읽을 수 없습니다.")
            return
        h, w = image.shape[:2]
        self.set_image(image, "불러오기", f"{path}\n({w}×{h})", source_file=path)

    # ---- 저장 ------------------------------------------------------------
    def save(self, analyse: bool) -> None:
        pid = self.edit_id.text().strip()
        if not pid:
            warn(self, "환자 ID를 입력하십시오.")
            self.edit_id.setFocus()
            return
        eye = "R" if self.radio_r.isChecked() else "L" if self.radio_l.isChecked() else ""
        if not eye:
            warn(self, "'우안(R)' 또는 '좌안(L)'을 선택하십시오.")
            return
        pachy = self.spin_pachy.value() or None
        if self.image is None and pachy is None:
            warn(self, "저장할 영상이나 각막두께 값이 없습니다.")
            return
        if self.edit_birth.text().strip() and parse_birth(self.edit_birth.text()) is None:
            warn(self, "생년월일 형식이 올바르지 않습니다. (예: 1960-05-17)")
            return
        name, sex = self.edit_name.text().strip(), self.cmb_sex.currentText()
        existing = self.ctx.db.get_patient(pid)
        if existing and ((existing["name"] and existing["name"] != name)
                         or (existing["sex"] and existing["sex"] != sex)):
            if not ask(self, "이 ID로 이름 또는 성별이 다른 환자 정보가 이미 있습니다.\n"
                             f"  기존: {existing['name']} / {existing['sex'] or '—'}\n"
                             f"  입력: {name} / {sex or '—'}\n\n"
                             "입력한 내용으로 환자 정보를 바꾸고 저장하시겠습니까?"):
                return
        now = datetime.now()
        self.ctx.db.upsert_patient(pid, name, sex, self.edit_birth.text().strip())
        stamp = f"{now:%Y%m%d_%H%M%S}_{eye}_{self.cmb_position.currentText()}"
        image_path = ""
        if self.image is not None:
            if self.source_file:
                image_path = images.store_file(self.ctx.data_dir, pid, stamp, self.source_file)
            else:
                image_path = images.store_array(self.ctx.data_dir, pid, stamp, self.image)
        exam_id = self.ctx.db.add_exam(
            patient_id=pid, exam_date=f"{now:%Y-%m-%d}", exam_time=f"{now:%H:%M:%S}",
            age=self.spin_age.value() or None, examiner=self.edit_examiner.text().strip(),
            comments=self.edit_comments.text().strip(), eye=eye,
            position=self.cmb_position.currentText(), source=self.source or "두께 측정",
            pachy=pachy, image_path=image_path, um_per_px=float(self.ctx.settings["um_per_px"]))
        had_image = self.image is not None
        self.clear_exam()
        self.reload_recent()
        if analyse and had_image:
            AnalysisDialog(self.ctx, exam_id, self).exec()
        self.saved.emit()
