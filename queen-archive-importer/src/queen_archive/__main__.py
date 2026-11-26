from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import data_directory
from .runtime import InstanceLock, setup_logging
from .storage import Journal


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Queen Archive Importer desktop")
    parser.add_argument("--state-dir", type=Path, default=data_directory())
    parser.add_argument(
        "--smoke-test", action="store_true", help="Create GUI, process events and exit (offscreen supported)"
    )
    args = parser.parse_args(argv)
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .ui.window import Window

    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("Queen Archive Importer")
    app.setOrganizationName("LocalArchive")
    app.setStyle("Fusion")
    try:
        with InstanceLock(args.state_dir):
            setup_logging(args.state_dir)
            window = Window(Journal(args.state_dir / "journal.sqlite3"))
            window.show()
            if args.smoke_test:
                QTimer.singleShot(150, app.quit)
            return app.exec()
    except Exception as exc:
        if args.smoke_test:
            raise
        QMessageBox.critical(None, "Queen Archive Importer", str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
