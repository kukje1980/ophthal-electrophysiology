"""화면 흐름 시험 (창을 띄우지 않는 offscreen 모드)."""
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QMessageBox

from specular_app import images, report
from specular_app.ui.analysis_dialog import AnalysisDialog
from specular_app.ui.common import AppContext, exam_images
from specular_app.ui.data_page import DataPage, export_exams
from specular_app.ui.dialogs import DeviceMonitorDialog, HistoryDialog, ImportDialog, OptionsDialog
from specular_app.ui.exam_page import ExamPage, age_on, parse_birth
from specular_app.ui.main_window import MainWindow, apply_style
from synth_images import hex_centers, render


@pytest.fixture(scope="session")
def app():
    application = QApplication.instance() or QApplication([])
    apply_style(application)
    return application


@pytest.fixture
def ctx(tmp_path, app, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(("warn", a[2])))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(("info", a[2])))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    context = AppContext(tmp_path / "data")
    context.shown = shown
    yield context
    context.close_db()


def sample_file(tmp_path, spacing=22):
    centers = hex_centers(480, 640, spacing, 2.0, seed=4)
    path = tmp_path / "세포영상.png"
    images.save_image(path, render(480, 640, centers))
    return path


def save_exam(ctx, tmp_path, pid="P-001", eye="R") -> int:
    page = ExamPage(ctx)
    page.edit_id.setText(pid)
    page.edit_name.setText("홍길동")
    page.cmb_sex.setCurrentText("남")
    page.edit_birth.setText("19600517")
    page.birth_changed()
    (page.radio_r if eye == "R" else page.radio_l).setChecked(True)
    page.spin_pachy.setValue(545)
    path = sample_file(tmp_path)
    page.set_image(images.load_image(path), "불러오기", str(path), source_file=str(path))
    page.save(analyse=False)
    assert page.image is None                     # 저장 뒤 검사 입력란은 비워진다
    return ctx.db.search_exams(patient_id=pid)[0]["id"]


def test_birth_helpers():
    from datetime import date
    assert parse_birth("1960-05-17") == date(1960, 5, 17)
    assert parse_birth("1960.13.40") is None and parse_birth("605") is None
    assert age_on(date(1960, 5, 17), date(2026, 5, 16)) == 65
    assert age_on(date(1960, 5, 17), date(2026, 5, 17)) == 66


def test_exam_requires_id_eye_and_content(ctx, tmp_path):
    page = ExamPage(ctx)
    page.save(analyse=False)
    page.edit_id.setText("P-9")
    page.save(analyse=False)
    page.radio_l.setChecked(True)
    page.save(analyse=False)
    assert [kind for kind, _ in ctx.shown] == ["warn"] * 3
    assert ctx.db.search_exams() == []
    page.spin_pachy.setValue(530)                 # 영상 없이 각막두께만 저장하는 검사
    page.save(analyse=False)
    exam = ctx.db.search_exams()[0]
    assert exam["pachy"] == 530 and exam["image_path"] == "" and exam["eye"] == "L"


def test_capture_analyse_save_and_report(ctx, tmp_path):
    exam_id = save_exam(ctx, tmp_path)
    exam = ctx.db.get_exam(exam_id)
    assert exam["method"] == "미분석" and exam["age"] is not None and exam["pachy"] == 545
    assert (ctx.data_dir / exam["image_path"]).is_file()

    dialog = AnalysisDialog(ctx, exam_id)
    assert dialog.image is not None
    dialog.auto_detect()
    auto_count = len(dialog.centers)
    assert dialog.result.stats.num > 300 and dialog.method == "자동"
    assert dialog.result.stats.cd is None         # 미보정 상태
    dialog.spin_um.setValue(1.0)
    assert dialog.result.stats.cd > 0

    dialog.on_click(QPointF(5.0, 5.0), False)     # 수동으로 중심 추가
    assert len(dialog.centers) == auto_count + 1 and dialog.method == "수동"
    dialog.on_click(QPointF(5.0, 5.0), True)      # 방금 찍은 점 삭제
    assert len(dialog.centers) == auto_count
    dialog.undo()
    assert len(dialog.centers) == auto_count + 1
    dialog.undo()
    from PySide6.QtCore import QRectF
    dialog.on_drag(QRectF(100, 100, 250, 300))
    assert dialog.roi == (100, 100, 250, 300)
    dialog.auto_detect()
    assert all(100 <= x <= 350 and 100 <= y <= 400 for x, y in dialog.centers)
    expected = dialog.result.stats
    assert dialog.save()

    saved = ctx.db.get_exam(exam_id)
    assert saved["method"] == "자동" and saved["num"] == expected.num
    assert saved["cd"] == pytest.approx(expected.cd) and saved["um_per_px"] == 1.0
    reopened = AnalysisDialog(ctx, exam_id)       # 다시 열어도 같은 결과
    assert reopened.result.stats.num == expected.num and reopened.roi == (100, 100, 250, 300)

    image, overlay = exam_images(ctx, saved)
    assert image is not None and overlay is not None
    out = tmp_path / "out"
    assert export_exams(ctx, [saved], out) == 2
    text = next(out.glob("*.txt")).read_text(encoding="utf-8-sig")
    assert "환자 ID\tP-001" in text and "홍길동" in text and f"NUM\t{expected.num}" in text
    assert next(out.glob("*.jpg")).stat().st_size > 20_000
    pdf = tmp_path / "report.pdf"
    report.write_pdf(pdf, [(saved, image, overlay), (saved, image, None)], "국제안과")
    assert pdf.read_bytes().startswith(b"%PDF") and pdf.stat().st_size > 10_000


def test_data_page_search_history_and_delete(ctx, tmp_path):
    first = save_exam(ctx, tmp_path, "P-001", "R")
    save_exam(ctx, tmp_path, "P-002", "L")
    page = DataPage(ctx)
    assert page.table.rowCount() == 2
    page.edit_id.setText("P-001")
    page.search()
    assert page.table.rowCount() == 1 and page.rows[0]["id"] == first
    page.delete_selected()                        # 선택 없이 누르면 안내만
    assert ctx.shown[-1][0] == "warn" and ctx.db.get_exam(first)
    HistoryDialog(ctx, "P-001").grab()
    image_file = ctx.data_dir / page.rows[0]["image_path"]
    page.table.selectRow(0)
    page.delete_selected()
    assert ctx.db.get_exam(first) is None and not image_file.exists()
    page.reset()
    assert page.table.rowCount() == 1


def test_analysis_dialog_without_image_file(ctx, tmp_path):
    exam_id = save_exam(ctx, tmp_path)
    (ctx.data_dir / ctx.db.get_exam(exam_id)["image_path"]).unlink()
    dialog = AnalysisDialog(ctx, exam_id)
    assert dialog.image is None and not dialog.btn_save.isEnabled()
    dialog.close()


def test_windows_and_dialogs_construct(ctx):
    window = MainWindow(ctx)
    window.show_page(1)
    window.show_page(0)
    assert "미보정" in window.status.text()
    options = OptionsDialog(ctx)
    options.edit_hospital.setText("국제안과")
    options.spin_um.setValue(0.8)
    options.apply()
    assert ctx.settings["hospital_name"] == "국제안과" and ctx.settings["um_per_px"] == 0.8
    window.update_status()
    assert "0.8000" in window.status.text()
    monitor = DeviceMonitorDialog(ctx)
    monitor.send()                                # 연결 안 된 상태에서 보내기 → 안내
    assert ctx.shown[-1][0] == "warn"
    monitor.done(0)
    importer = ImportDialog(ctx)
    importer.run()                                # 폴더 미지정 → 안내
    assert ctx.shown[-1][0] == "warn"


def test_backup_and_restore_through_main_window(ctx, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    exam_id = save_exam(ctx, tmp_path)
    window = MainWindow(ctx)
    archive = tmp_path / "백업.zip"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(archive), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(archive), ""))
    window.do_backup()
    assert archive.is_file() and ctx.shown[-1][0] == "info"

    ctx.db.delete_exam(exam_id)
    window.do_restore()
    assert ctx.shown[-1] == ("info", ctx.shown[-1][1]) and "복구를 마쳤습니다" in ctx.shown[-1][1]
    assert ctx.db.get_exam(exam_id) is not None           # 지웠던 검사가 돌아왔다
    assert window.data_page.table.rowCount() == 1

    archive.write_bytes(b"not a zip")
    window.do_restore()
    assert ctx.shown[-1][0] == "warn"
    assert ctx.db.get_exam(exam_id) is not None           # 실패해도 데이터는 그대로


def test_video_dialog_reports_missing_device(ctx, app, monkeypatch):
    import cv2
    from specular_app.ui.dialogs import VideoGrabDialog

    class NoCamera:
        def __init__(self, *a): pass
        def isOpened(self): return False
        def release(self): pass

    monkeypatch.setattr(cv2, "VideoCapture", NoCamera)
    dialog = VideoGrabDialog(ctx)
    dialog.open_device()
    assert "열 수 없습니다" in dialog.view.text() and not dialog.btn_grab.isEnabled()
    dialog.done(0)


def test_video_dialog_freezes_a_frame(ctx, app, monkeypatch):
    import cv2
    import numpy as np
    from specular_app.ui.dialogs import VideoGrabDialog

    class FakeCamera:
        def __init__(self, *a): self.n = 0
        def isOpened(self): return True
        def release(self): pass
        def read(self):
            self.n += 1
            return True, np.full((48, 64, 3), self.n, np.uint8)

    monkeypatch.setattr(cv2, "VideoCapture", FakeCamera)
    dialog = VideoGrabDialog(ctx)
    dialog.open_device()
    dialog.tick()
    dialog.tick()
    dialog.toggle_freeze()
    dialog.tick()                                 # 정지 중에는 영상이 바뀌지 않는다
    assert dialog.frame[0, 0, 0] == 2 and dialog.btn_use.isEnabled()
    dialog.done(1)
