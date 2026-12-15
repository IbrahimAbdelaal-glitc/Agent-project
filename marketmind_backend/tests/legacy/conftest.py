# The team's test file imports `database_manager` as a top-level module.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "db"))
