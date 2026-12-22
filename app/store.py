"""JSON files shared by the page and the background import: one reader or writer at a time, never half-written."""
import json
import os
import threading
import time
from pathlib import Path

lock = threading.RLock()


def read(path: Path, default):
    with lock:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write(path: Path, data) -> None:
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        for left in range(40, -1, -1):
            try:
                os.replace(tmp, path)  # a crash mid-save leaves the old file intact
                return
            except PermissionError:  # Windows: another program (antivirus, backup) has the file open for a moment
                if not left:
                    raise
                time.sleep(0.05)
