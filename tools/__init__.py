"""Developer checks, Windows packaging and release tools."""

import sys
from pathlib import Path

# Tools imported as modules use the same paths as scripts launched from app/.
# An isolated verification run must load application code only from the Windows build.
_APP = str(Path(__file__).resolve().parents[1] / "app")
if not sys.flags.isolated and _APP not in sys.path:
    sys.path.insert(0, _APP)
