# SentinelAI desktop UI. Run with: uv run python -m src.ui

import sys

from dotenv import load_dotenv
from PySide6.QtWidgets import QApplication

from src.modules.sandbox import cleanup_stale_sandboxes

from . import theme
from .main_window import MainWindow
from .settings import load


def main() -> int:
    load_dotenv()  # TAVILY_API_KEY etc. stay host-side, never enter the sandbox
    cleanup_stale_sandboxes()  # containers only; workspaces persist
    settings = load()
    settings.apply()

    app = QApplication(sys.argv)
    app.setStyleSheet(theme.QSS)
    window = MainWindow(settings)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
