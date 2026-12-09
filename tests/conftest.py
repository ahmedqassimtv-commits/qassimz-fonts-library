import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
for extra in (REPO / "tools", REPO / "tests"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
