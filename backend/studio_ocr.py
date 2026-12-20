"""Local OCR. Return proposed lines without touching saved labels."""

import os
import shutil
import subprocess
from functools import lru_cache
from threading import BoundedSemaphore

from fastapi import HTTPException

slots = BoundedSemaphore(1)


@lru_cache
def languages():
    if not shutil.which("tesseract"):
        return []
    try:
        result = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return [lang for lang in result.stdout.splitlines()[1:] if lang and lang != "osd"]


def recognize(path, language):
    available = languages()
    if not available:
        raise HTTPException(
            503, "Install Tesseract and a language pack, then restart Studio."
        )
    if language not in available:
        raise HTTPException(422, "Choose an installed OCR language.")
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "OCR is busy. Try again shortly.")
    try:
        result = subprocess.run(
            ["tesseract", str(path), "stdout", "-l", language, "--psm", "11", "tsv"],
            timeout=45,
            capture_output=True,
            check=True,
            encoding="utf-8",
            env={**os.environ, "OMP_THREAD_LIMIT": "2"},
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "OCR exceeded 45 seconds. Try a smaller image.")
    except (OSError, subprocess.CalledProcessError):
        raise HTTPException(503, "Tesseract could not read this image.")
    finally:
        slots.release()
    groups = {}
    for row in result.stdout.splitlines()[1:]:
        fields = row.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5" or not fields[11].strip():
            continue
        x, y, w, h = map(int, fields[6:10])
        key = tuple(fields[1:5])
        groups.setdefault(key, []).append(
            (x, y, x + w, y + h, float(fields[10]), fields[11].strip())
        )
    lines = []
    for words in groups.values():
        x = min(w[0] for w in words)
        y = min(w[1] for w in words)
        lines.append(
            {
                "x": x,
                "y": y,
                "width": max(w[2] for w in words) - x,
                "height": max(w[3] for w in words) - y,
                "confidence": round(sum(w[4] for w in words) / len(words), 1),
                "text": " ".join(w[5] for w in words),
            }
        )
    return {"text": "\n".join(line["text"] for line in lines), "lines": lines}
