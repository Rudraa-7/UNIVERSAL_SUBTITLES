"""Entry point for the Screen Subtitles app."""

import os
import sys

from PySide6.QtWidgets import QApplication

from app.control_window import ControlWindow


def main() -> int:
    # The windowed .exe has no console. Libraries that print download
    # progress would fail without these streams.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

    app = QApplication(sys.argv)
    app.setApplicationName("Screen Subtitles")
    app.setOrganizationName("ScreenSubtitles")

    window = ControlWindow()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
