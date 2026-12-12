"""메인 창."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
    QPushButton, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__, backup
from .common import AppContext, ask, info, warn
from .data_page import DataPage
from .dialogs import DeviceMonitorDialog, ImportDialog, OptionsDialog
from .exam_page import ExamPage

STYLE = """
QWidget { font-size: 10pt; }
QMainWindow, QDialog { background: #f4f5f7; }
#nav { background: #1f2933; }
#nav QPushButton { color: #e4e7eb; background: transparent; border: none; text-align: left;
                   padding: 11px 18px; font-size: 11pt; }
#nav QPushButton:hover { background: #323f4b; }
#nav QPushButton:checked { background: #0b7285; color: white; font-weight: bold; }
#nav QLabel { color: #9aa5b1; padding: 14px 18px 6px 18px; }
#nav QLabel#title { color: white; font-size: 13pt; font-weight: bold; padding: 18px 18px 4px 18px; }
QGroupBox { font-weight: bold; border: 1px solid #cbd2d9; border-radius: 6px; margin-top: 10px;
            padding: 10px 8px 8px 8px; background: white; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QPushButton { padding: 7px 14px; border: 1px solid #9aa5b1; border-radius: 4px; background: white; }
QPushButton:hover { background: #e4e7eb; }
QPushButton:disabled { color: #9aa5b1; }
QPushButton#primary { background: #0b7285; color: white; border-color: #0b7285; font-weight: bold; }
QPushButton#primary:hover { background: #0c8599; }
QPushButton#primary:disabled { background: #9aa5b1; border-color: #9aa5b1; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit { padding: 5px; border: 1px solid #9aa5b1;
            border-radius: 4px; background: white; }
QTableWidget { background: white; alternate-background-color: #f1f3f5; gridline-color: #dee2e6; }
QHeaderView::section { background: #e4e7eb; padding: 5px; border: none;
                       border-right: 1px solid #cbd2d9; font-weight: bold; }
"""

HELP = """
<h3>사용 순서</h3>
<ol>
<li><b>검사</b> — 환자 ID를 입력하고(기존 환자는 Enter로 불러옴) 눈과 촬영 위치를 고른 뒤
    <i>영상 취득(비디오)</i> 또는 <i>영상 불러오기(파일)</i>로 영상을 넣고 <i>저장 후 분석</i>을 누릅니다.</li>
<li><b>세포 분석</b> — <i>자동 분석</i>을 누르면 세포 중심(빨간 점)과 경계가 표시됩니다.
    잘못 잡힌 곳은 왼쪽 클릭으로 중심을 추가하고 오른쪽 클릭으로 지워서 고칩니다.
    흐린 부분을 빼려면 <i>분석 영역 지정</i>으로 사각형을 끌어 놓고 다시 자동 분석합니다.</li>
<li><b>데이터 보기</b> — 검색, 재분석, 환자 이력(추이 그래프), 인쇄, PDF, JPG+TXT 내보내기, 삭제.</li>
</ol>
<h3>결과 항목</h3>
<p>NUM 세포 수 · CD 세포 밀도(cells/mm²) · AVE 평균 면적 · SD 표준편차 · CV 변이계수(%) ·
MAX/MIN 최대·최소 면적 · 6A 육각형 세포 비율(%) · Pachy 각막두께(µm)</p>
<p>가장자리 세포(완전히 둘러싸이지 않은 세포)는 계산에서 빠집니다.
경계선 색: 초록 6각형, 주황 5각형, 파랑 7각형, 보라 그 외.</p>
<h3>보정</h3>
<p>면적과 밀도는 <b>µm/픽셀</b> 보정값이 있어야 계산됩니다. 길이를 아는 눈금 영상을 불러와
분석 화면의 <i>길이 보정(두 점 찍기)</i>으로 구하거나, 옵션에 값을 직접 입력하십시오.
미보정 상태에서는 면적이 픽셀² 로 표시되고 CD는 비어 있습니다.</p>
<h3>장비 통신</h3>
<p>시리얼 포트(기본 9600 bps, 짝수 패리티, 8비트, 정지 1)로 장비가 보내는 데이터를 보고 기록합니다.
장비의 명령 형식이 확인되지 않아 자동 촬영·자동 두께 수신은 지원하지 않습니다.
각막두께는 검사 화면에서 직접 입력합니다.</p>
<h3>백업</h3>
<p><i>백업</i>은 검사 DB·설정·영상을 zip 한 개로 만듭니다. <i>복구</i>는 그 zip으로 되돌리며,
복구 전의 데이터는 지우지 않고 '복구전_...' 폴더로 옮겨 둡니다.</p>
"""


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("도움말")
        self.resize(680, 600)
        browser = QTextBrowser()
        browser.setHtml(f"<h2>{APP_NAME} {__version__}</h2>" + HELP)
        btn = QPushButton("닫기")
        btn.clicked.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(browser)
        lay.addWidget(btn, 0, Qt.AlignRight)


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1280, 800)

        self.stack = QStackedWidget()
        nav = QWidget()
        nav.setObjectName("nav")
        nav.setFixedWidth(200)
        nav_lay = QVBoxLayout(nav)
        nav_lay.setContentsMargins(0, 0, 0, 12)
        nav_lay.setSpacing(0)
        title = QLabel("각막내피세포\n검사 시스템")
        title.setObjectName("title")
        nav_lay.addWidget(title)

        self.page_group = QButtonGroup(self)
        self.btn_exam = self._nav(nav_lay, "검사", checkable=True)
        self.btn_data = self._nav(nav_lay, "데이터 보기", checkable=True)
        self.page_group.addButton(self.btn_exam, 0)
        self.page_group.addButton(self.btn_data, 1)
        self.page_group.idClicked.connect(self.show_page)
        nav_lay.addWidget(QLabel("도구"))
        self._nav(nav_lay, "장비 통신", self.open_device)
        self._nav(nav_lay, "기존 KSS 데이터 이관", self.open_import)
        self._nav(nav_lay, "백업", self.do_backup)
        self._nav(nav_lay, "복구", self.do_restore)
        self._nav(nav_lay, "옵션", self.open_options)
        nav_lay.addStretch(1)
        self._nav(nav_lay, "도움말 (F1)", lambda: HelpDialog(self).exec()).setShortcut("F1")
        self._nav(nav_lay, "종료", self.close)

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(nav)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.status = QLabel()
        self.statusBar().addPermanentWidget(self.status, 1)
        self.build_pages()

    def _nav(self, layout, text: str, slot=None, checkable: bool = False) -> QPushButton:
        btn = QPushButton(text)
        btn.setCheckable(checkable)
        btn.setCursor(Qt.PointingHandCursor)
        if slot:
            btn.clicked.connect(slot)
        layout.addWidget(btn)
        return btn

    def build_pages(self) -> None:
        while self.stack.count():
            widget = self.stack.widget(0)
            self.stack.removeWidget(widget)
            widget.deleteLater()
        self.exam_page = ExamPage(self.ctx)
        self.data_page = DataPage(self.ctx)
        self.exam_page.saved.connect(self.data_page.search)
        self.stack.addWidget(self.exam_page)
        self.stack.addWidget(self.data_page)
        self.btn_exam.setChecked(True)
        self.update_status()

    def show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if index == 1:
            self.data_page.search()
        else:
            self.exam_page.reload_recent()

    def update_status(self) -> None:
        s = self.ctx.settings
        um = f"{s['um_per_px']:.4f} µm/픽셀" if s["um_per_px"] else "미보정"
        port = s["serial_port"] or "미설정"
        self.status.setText(f"  데이터 폴더: {self.ctx.data_dir}    |    영상 보정: {um}    |    "
                            f"통신 포트: {port}")

    # ---- 도구 ------------------------------------------------------------
    def open_device(self) -> None:
        DeviceMonitorDialog(self.ctx, self).exec()
        self.update_status()

    def open_options(self) -> None:
        if OptionsDialog(self.ctx, self).exec():
            self.update_status()

    def open_import(self) -> None:
        dialog = ImportDialog(self.ctx, self)
        dialog.exec()
        if dialog.imported:
            self.exam_page.reload_recent()
            self.data_page.search()

    def do_backup(self) -> None:
        name = f"각막내피검사_백업_{datetime.now():%Y%m%d_%H%M%S}.zip"
        path, _ = QFileDialog.getSaveFileName(self, "백업 파일 저장", name, "백업 파일 (*.zip)")
        if not path:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.ctx.checkpoint()
            count = backup.create_backup(self.ctx.data_dir, Path(path))
        except (OSError, backup.BackupError) as exc:
            QApplication.restoreOverrideCursor()
            warn(self, f"백업하지 못했습니다.\n{exc}", "백업 오류")
            return
        QApplication.restoreOverrideCursor()
        info(self, f"백업을 마쳤습니다. (파일 {count}개)\n{path}")

    def do_restore(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "복구할 백업 파일", "", "백업 파일 (*.zip)")
        if not path:
            return
        if not ask(self, "현재 데이터를 백업 파일의 내용으로 되돌립니다.\n"
                         "현재 데이터는 지우지 않고 '복구전_...' 폴더로 옮겨 둡니다.\n\n계속하시겠습니까?",
                   "데이터 복구"):
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.ctx.checkpoint()
        self.ctx.close_db()
        error = None
        try:
            count = backup.restore_backup(Path(path), self.ctx.data_dir)
        except (OSError, backup.BackupError) as exc:
            error = exc
        self.ctx.reopen()
        self.build_pages()
        QApplication.restoreOverrideCursor()
        if error:
            warn(self, f"복구하지 못했습니다.\n{error}", "복구 오류")
        else:
            info(self, f"복구를 마쳤습니다. (파일 {count}개)")


def apply_style(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Malgun Gothic", "맑은 고딕", "Noto Sans CJK KR", "NanumGothic",
                      "WenQuanYi Zen Hei"])
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(STYLE)
