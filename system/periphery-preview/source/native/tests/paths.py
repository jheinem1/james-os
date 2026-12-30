"""Keep new qualification output separate from the retained Fedora 44 evidence."""
import os
from pathlib import Path
import sys

NATIVE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NATIVE))
from runtime_target import BUILD

RESULTS = Path(os.environ.get("PERIPHERY_RESULTS_DIR", BUILD / "results")).resolve()
