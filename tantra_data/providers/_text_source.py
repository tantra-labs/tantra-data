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
                members = [n for n in zf.namelist() if not n.endswith("/")]
                if len(members) != 1:
                    raise error(f"expected exactly one file in zip, found {members}")
                raw = zf.read(members[0])
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise error(f"source is not valid UTF-8: {exc}") from exc
    except (OSError, zipfile.BadZipFile) as exc:
        raise error(f"unreadable source: {exc}") from exc
