"""Structural PDF facts computed while streaming bytes into a private staging file."""
import hashlib
from itertools import chain
from typing import NamedTuple


class PdfFacts(NamedTuple):
    size: int
    sha256: str
    magic: bool
    eof: bool


def scan_stream(source, destination=None, limit=None, initial=b""):
    digest = hashlib.sha256()
    count = 0
    prefix = b""
    tail = b""
    for chunk in chain((initial,), iter(lambda: source.read(65536), b"")):
        count += len(chunk)
        if limit is not None and count > limit:
            raise ValueError("PDF exceeds size limit")
        digest.update(chunk)
        if destination is not None:
            destination.write(chunk)
        prefix = (prefix + chunk[:5])[:5]
        tail = (tail + chunk)[-8192:]
    return PdfFacts(count, digest.hexdigest(), prefix == b"%PDF-", b"%%EOF" in tail)
