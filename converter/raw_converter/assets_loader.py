from functools import lru_cache
import json
from pathlib import Path
import sys

HOME = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))


def file_key(path):
    path = Path(path)
    stat = path.stat()
    return path, stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=32)
def _load_profile(path, mtime_ns, size):
    return json.loads(path.read_text(encoding='utf-8'))


def load_profile(path):
    return _load_profile(*file_key(path))
