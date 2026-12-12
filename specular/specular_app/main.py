"""프로그램 시작점."""
from __future__ import annotations

import sys
import traceback

from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME
from .ui.common import AppContext
from .ui.main_window import MainWindow, apply_style


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    apply_style(app)

    def on_error(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        sys.stderr.write(text)
        QMessageBox.critical(None, "오류", f"예기치 않은 오류가 발생했습니다.\n\n{value}\n\n{text[-1500:]}")

    sys.excepthook = on_error
    try:
        ctx = AppContext()
    except Exception as exc:
        QMessageBox.critical(None, "오류", f"데이터베이스를 열 수 없어 프로그램을 시작할 수 없습니다.\n{exc}")
        return 1
    window = MainWindow(ctx)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
