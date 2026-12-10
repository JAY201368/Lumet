from functools import lru_cache
import json
from pathlib import Path
import sys

HOME = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))


@lru_cache(maxsize=32)
def load_profile(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))
