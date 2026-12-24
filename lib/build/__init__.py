import sys
from pathlib import Path

# The modules here use lib/maint. This makes it importable for "python3 -m lib.build.natives" too.
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
