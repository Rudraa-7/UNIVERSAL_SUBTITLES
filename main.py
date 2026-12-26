"""Entry point for the Screen Subtitles app."""

import sys

from PySide6.QtWidgets import QApplication

from app.control_window import ControlWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Screen Subtitles")
    app.setOrganizationName("ScreenSubtitles")

    window = ControlWindow()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
