"""Starts the worker from any folder, without that folder's files being importable."""
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parent.parent)

from worker.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
