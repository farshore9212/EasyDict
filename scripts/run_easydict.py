"""Entry point for PyInstaller and for running from a source checkout
(e.g. the launch-at-login registry entry): ``pythonw scripts/run_easydict.py``."""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if (_ROOT / "easydict_win").is_dir() and str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from easydict_win.startup import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
