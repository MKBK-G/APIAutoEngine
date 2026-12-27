"""In-process input for the isolated login check. No paths, logging or network here.

The caller supplies the authorized in-memory PNGs, a local Windows.Media.Ocr
reader returning lines of (text, left, right) words, and a single-use consumer.
Never register this as a YAML keyword that logs arguments or stores variables.
"""
import re
from contextlib import ExitStack
from statistics import median
from typing import NamedTuple

from PIL import Image, ImageOps


class InputBlocked(Exception):
    """Fixed reason only. No image contents or recognized text."""


class Field(NamedTuple):
    size: tuple
    crop: tuple  # right and bottom excluded
    ink: tuple   # inclusive coordinates in the original PNG


ENTERPRISE = Field((625, 332), (37, 142, 207, 182), (49, 153, 190, 169))
GOVERNMENT = Field((586, 324), (70, 126, 240, 166), (82, 137, 224, 153))
PASSWORD = Field((625, 332), (37, 255, 170, 300), (47, 267, 151, 288))


def _require(ok):
    if not ok:
        raise InputBlocked("input_not_verified")


def _prepare(image, field, stack):
    _require(image.size == field.size)
    x, y, _, _ = field.crop
    left, top, right, bottom = field.ink
    # Expand by four on each side and convert inclusive to exclusive bounds.
    box = left - x - 4, top - y - 4, right - x + 5, bottom - y + 5
    keep = stack.enter_context
    crop = keep(image.crop(field.crop))
    _require(0 < box[0] < box[2] < crop.width and 0 < box[1] < box[3] < crop.height)
    gray = keep(crop.convert("L"))
    if median(gray.tobytes()) < 128:
        gray = keep(ImageOps.invert(gray))
    bg = int(median(gray.tobytes()))
    inner = keep(gray.crop(box))
    lo = inner.getextrema()[0]
    _require(bg - lo > 20)
    cutoff = bg - 0.10 * (bg - lo)
    cleaned = keep(Image.new("L", gray.size, bg))
    cleaned.paste(keep(inner.point(lambda p: bg if p > cutoff else p)), box)
    mask = keep(cleaned.point(lambda p: 255 if p < (bg + lo) / 2 else 0))
    rect = mask.getbbox()
    _require(rect is not None)
    a, b, c, d = rect
    _require(box[0] < a < c < box[2] and box[1] < b < d < box[3])
    observed = (a + x, b + y, c + x - 1, d + y - 1)
    _require(all(abs(p - q) <= 3 for p, q in zip(observed, field.ink)))
    return cleaned, bg, d - b


def read_field(image, field, read_words):
    """All three readings must match exactly. No string trimming or substitution."""
    try:
        _require(field in (ENTERPRISE, GOVERNMENT, PASSWORD))
        with ExitStack() as stack:
            cleaned, bg, height = _prepare(image, field, stack)
            samples = []
            for target in (32, 44, 56):
                ratio = target / height
                size = tuple(round(side * ratio) for side in cleaned.size)
                with cleaned.resize(size, Image.Resampling.LANCZOS) as block:
                    with ImageOps.expand(block, border=target, fill=bg) as padded:
                        rows = [row for row in read_words(padded) if row]
                _require(len(rows) == 1)
                row = rows[0]
                _require(all(word[0] and word[2] > word[1] for word in row))
                _require(all(r[1] - l[2] < 0.30 * target for l, r in zip(row, row[1:])))
                samples.append("".join(word[0] for word in row))
            text = samples[0]
            _require(all(sample == text for sample in samples))
            if field == PASSWORD:
                _require(re.fullmatch(r"[!-~]+", text) and "**" not in text and "..." not in text)
            else:
                _require(re.fullmatch(r"[0-9]{11}", text))
            return text
    except Exception:
        # Drop the original exception, including any diagnostic text from the OCR provider.
        pass
    raise InputBlocked("input_not_verified")


def use_input(role, enterprise_png, government_png, read_words, consume):
    if role == "enterprise":
        _require(government_png is None)
        account = read_field(enterprise_png, ENTERPRISE, read_words)
    elif role == "government":
        _require(government_png is not None and government_png is not enterprise_png)
        account = read_field(government_png, GOVERNMENT, read_words)
    else:
        raise InputBlocked("role_not_permitted")
    password = read_field(enterprise_png, PASSWORD, read_words)
    consume((account, password))
