"""데이터 보기: 검색, 분석 열기, 환자 이력, 인쇄, PDF, 파일 내보내기, 삭제."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDate, QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import report
from ..images import safe_name
from ..report import fmt
from .analysis_dialog import AnalysisDialog
from .common import METHODS, AppContext, ask, exam_images, info, warn
from .dialogs import HistoryDialog

COLUMNS = [
    ("exam_date", "검사일", None), ("exam_time", "시간", None), ("patient_id", "환자 ID", None),
    ("name", "이름", None), ("sex", "성별", None), ("age", "나이", 0), ("eye", "눈", None),
    ("position", "위치", None), ("method", "방법", None), ("num", "NUM", 0), ("cd", "CD", 0),
    ("cv", "CV", 1), ("hex6", "6A", 1), ("pachy", "Pachy", 0), ("examiner", "검사자", None),
    ("comments", "코멘트", None),
]


class DataPage(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.rows: list[dict] = []
        self._build()
        self.search()

    def _build(self) -> None:
        self.edit_id = QLineEdit()
        self.edit_id.setPlaceholderText("환자 ID")
        self.edit_name = QLineEdit()
        self.edit_name.setPlaceholderText("이름")
        self.chk_date = QCheckBox("기간")
        self.date_from = QDateEdit(QDate.currentDate().addMonths(-1))
        self.date_to = QDateEdit(QDate.currentDate())
        for d in (self.date_from, self.date_to):
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy-MM-dd")
            d.setEnabled(False)
        self.chk_date.toggled.connect(self.date_from.setEnabled)
        self.chk_date.toggled.connect(self.date_to.setEnabled)
        self.cmb_eye = QComboBox()
        self.cmb_eye.addItem("눈: 전체", "")
        self.cmb_eye.addItem("우안 (R)", "R")
        self.cmb_eye.addItem("좌안 (L)", "L")
        self.cmb_method = QComboBox()
        self.cmb_method.addItem("방법: 전체", "")
        for m in METHODS:
            self.cmb_method.addItem(m, m)
        btn_search = QPushButton("검색")
        btn_search.setObjectName("primary")
        btn_search.clicked.connect(self.search)
        btn_reset = QPushButton("초기화")
        btn_reset.clicked.connect(self.reset)
        for edit in (self.edit_id, self.edit_name):
            edit.returnPressed.connect(self.search)
        bar = QHBoxLayout()
        for w in (self.edit_id, self.edit_name, self.chk_date, self.date_from, QLabel("~"),
                  self.date_to, self.cmb_eye, self.cmb_method, btn_search, btn_reset):
            bar.addWidget(w)
        bar.addStretch(1)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([title for _, title, _ in COLUMNS])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.Stretch)
        self.table.doubleClicked.connect(self.open_analysis)
        self.table.itemSelectionChanged.connect(self.show_preview)

        self.preview = QLabel("검사를 선택하면\n영상이 표시됩니다.")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedWidth(300)
        self.preview.setStyleSheet("background:#101214; color:#adb5bd;")
        middle = QHBoxLayout()
        middle.addWidget(self.table, 1)
        middle.addWidget(self.preview)

        self.lbl_count = QLabel()
        buttons = QHBoxLayout()
        buttons.addWidget(self.lbl_count)
        buttons.addStretch(1)
        for text, slot, primary in [("분석 열기", self.open_analysis, True),
                                    ("환자 이력", self.history, False),
                                    ("인쇄", self.print_selected, False),
                                    ("PDF 저장", self.save_pdf, False),
                                    ("파일 내보내기 (JPG+TXT)", self.export_files, False),
                                    ("삭제", self.delete_selected, False)]:
            btn = QPushButton(text)
            if primary:
                btn.setObjectName("primary")
            btn.clicked.connect(slot)
            buttons.addWidget(btn)

        lay = QVBoxLayout(self)
        lay.addLayout(bar)
        lay.addLayout(middle, 1)
        lay.addLayout(buttons)

    # ---- 검색 ------------------------------------------------------------
    def reset(self) -> None:
        self.edit_id.clear()
        self.edit_name.clear()
        self.chk_date.setChecked(False)
        self.cmb_eye.setCurrentIndex(0)
        self.cmb_method.setCurrentIndex(0)
        self.search()

    def search(self) -> None:
        use_date = self.chk_date.isChecked()
        self.rows = self.ctx.db.search_exams(
            patient_id=self.edit_id.text().strip(), name=self.edit_name.text().strip(),
            date_from=self.date_from.date().toString("yyyy-MM-dd") if use_date else "",
            date_to=self.date_to.date().toString("yyyy-MM-dd") if use_date else "",
            eye=self.cmb_eye.currentData(), method=self.cmb_method.currentData())
        self.table.setRowCount(len(self.rows))
        for r, exam in enumerate(self.rows):
            for c, (key, _, digits) in enumerate(COLUMNS):
                value = exam.get(key)
                if digits is None:
                    item = QTableWidgetItem(str(value or ""))
                else:
                    item = QTableWidgetItem("" if value is None else fmt(value, digits))
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(r, c, item)
        self.lbl_count.setText(f"검색 결과: {len(self.rows)}건")
        self.show_preview()

    def selected(self) -> list[dict]:
        indexes = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.rows[i] for i in indexes if i < len(self.rows)]

    def need_selection(self) -> list[dict]:
        chosen = self.selected()
        if not chosen:
            warn(self, "먼저 목록에서 검사를 선택하십시오.")
        return chosen

    def show_preview(self) -> None:
        chosen = self.selected()
        if len(chosen) != 1:
            self.preview.clear()
            self.preview.setText("검사를 선택하면\n영상이 표시됩니다." if not chosen
                                 else f"{len(chosen)}건 선택됨")
            return
        image, overlay = exam_images(self.ctx, chosen[0])
        shown = overlay or image
        if shown is None:
            self.preview.clear()
            self.preview.setText("영상 없음")
            return
        from PySide6.QtGui import QPixmap
        self.preview.setPixmap(QPixmap.fromImage(shown).scaled(
            self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    # ---- 동작 ------------------------------------------------------------
    def open_analysis(self, *_args) -> None:
        chosen = self.need_selection()
        if not chosen:
            return
        if not chosen[0]["image_path"]:
            warn(self, "이 검사에는 영상이 없습니다.")
            return
        AnalysisDialog(self.ctx, chosen[0]["id"], self).exec()
        self.search()

    def history(self) -> None:
        chosen = self.need_selection()
        if chosen:
            HistoryDialog(self.ctx, chosen[0]["patient_id"], self).exec()

    def _pages(self, exams: list[dict]):
        with_overlay = bool(self.ctx.settings["print_overlay"])
        for exam in exams:
            image, overlay = exam_images(self.ctx, exam)
            yield exam, image, overlay if with_overlay else None

    def print_selected(self) -> None:
        chosen = self.need_selection()
        if not chosen:
            return
        printer = QPrinter(QPrinter.HighResolution)
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle("인쇄")
        if dialog.exec() != QPrintDialog.Accepted:
            return
        painter = QPainter(printer)
        try:
            for i, (exam, image, overlay) in enumerate(self._pages(chosen)):
                if i:
                    printer.newPage()
                rect = QRectF(printer.pageLayout().paintRectPixels(printer.resolution()))
                rect.moveTo(0, 0)
                report.paint_report(painter, rect, exam, self.ctx.settings["hospital_name"],
                                    image, overlay)
        finally:
            painter.end()

    def save_pdf(self) -> None:
        chosen = self.need_selection()
        if not chosen:
            return
        first = chosen[0]
        default = f"{safe_name(first['patient_id'])}_{first['exam_date']}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "PDF 저장", default, "PDF (*.pdf)")
        if not path:
            return
        report.write_pdf(path, list(self._pages(chosen)), self.ctx.settings["hospital_name"])
        info(self, f"PDF로 저장했습니다. ({len(chosen)}쪽)\n{path}")

    def export_files(self) -> None:
        chosen = self.need_selection()
        if not chosen:
            return
        folder = QFileDialog.getExistingDirectory(self, "내보낼 폴더",
                                                  self.ctx.settings["export_dir"])
        if not folder:
            return
        written = export_exams(self.ctx, chosen, Path(folder))
        info(self, f"{len(chosen)}건을 내보냈습니다. (파일 {written}개)\n{folder}")

    def delete_selected(self) -> None:
        chosen = self.need_selection()
        if not chosen:
            return
        if not ask(self, f"선택한 검사 {len(chosen)}건을 삭제하시겠습니까?\n"
                         "영상 파일도 함께 삭제되며 되돌릴 수 없습니다.", "삭제 확인"):
            return
        for exam in chosen:
            relative = self.ctx.db.delete_exam(exam["id"])
            path = self.ctx.abspath(relative)
            if path and path.is_file():
                path.unlink()
        self.search()


def export_exams(ctx: AppContext, exams: list[dict], folder: Path) -> int:
    """검사마다 결과지 JPG와 결과 TXT를 만든다. 만든 파일 수를 돌려준다."""
    folder.mkdir(parents=True, exist_ok=True)
    hospital = ctx.settings["hospital_name"]
    written = 0
    for exam in exams:
        stem = "_".join([safe_name(exam["patient_id"]), exam["exam_date"].replace("-", ""),
                         exam["exam_time"].replace(":", ""), exam["eye"] or "X", str(exam["id"])])
        image, overlay = exam_images(ctx, exam)
        if not ctx.settings["print_overlay"]:
            overlay = None
        if report.render_image(exam, hospital, image, overlay).save(str(folder / f"{stem}.jpg"),
                                                                    "JPG", 92):
            written += 1
        (folder / f"{stem}.txt").write_text(report.export_text(exam, hospital), encoding="utf-8-sig")
        written += 1
    return written
