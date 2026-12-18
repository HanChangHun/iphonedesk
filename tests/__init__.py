"""Offline regression tests for iPhone Desk."""

import sys
from pathlib import Path

# Support individual suites run with python -m unittest tests.test_name.
# An isolated verification run must load application code only from the Windows build.
_APP = str(Path(__file__).resolve().parents[1] / "app")
if not sys.flags.isolated and _APP not in sys.path:
    sys.path.insert(0, _APP)
