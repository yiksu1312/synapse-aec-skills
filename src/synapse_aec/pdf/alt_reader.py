"""Optional independent OCR, with no four-character vocabulary restriction."""

import shutil
import subprocess

from ..adapters.csv_input import InputError
from .locator import dependencies
from .reading import refine, sample
from .symbols import SHEET


def executable():
    exe = shutil.which("tesseract")
    if not exe:
        raise InputError("Install Tesseract with English language data for --second-ocr.")
    return exe


def alternative(im, x, y, r, kind, exe):
    cv, np = dependencies()
    x, y, r = refine(im, x, y, r, kind)
    rect = kind == "rectangle"
    w, h = (0.97, 0.41) if rect else (0.87, 0.34)
    ink = sample(im, x, y, r, w, h, round(96 * w / h), 96)
    # Suppress grey paper and retain localized ink strokes.
    v = np.uint8(255 - 255 * np.clip((ink - 0.12) * 1.3, 0, 1))
    v = cv.copyMakeBorder(v, 28, 28, 28, 28, cv.BORDER_CONSTANT, value=255)
    payload = cv.imencode(".png", v)[1].tobytes()
    try:
        result = subprocess.run(
            [
                exe,
                "stdin",
                "stdout",
                "-l",
                "eng",
                "--psm",
                "7",
                "-c",
                "tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-",
            ],
            input=payload,
            capture_output=True,
            timeout=6,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise InputError("Local Tesseract failed. Check English language data.") from exc
    value = result.stdout.decode("ascii", errors="replace").strip()
    return value if SHEET.fullmatch(value) else None
