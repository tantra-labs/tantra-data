"""Shared helper: read CSV text from a path, bytes, text or a ``.zip`` archive."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path


def read_text_source(source: str | bytes | Path, error: type[ValueError]) -> str:
    """Return decoded text. ``str`` is treated as CSV text; ``Path`` as a file."""
    try:
        if isinstance(source, Path):
            raw = source.read_bytes()
        elif isinstance(source, str):
            return source.lstrip("﻿")
        else:
            raw = source
        if raw[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                raw = zf.read(zf.namelist()[0])
        return raw.decode("utf-8-sig", errors="replace")
    except (OSError, zipfile.BadZipFile, IndexError) as exc:
        raise error(f"unreadable source: {exc}") from exc
