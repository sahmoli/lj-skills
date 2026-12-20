"""Console messages tolerate legacy encodings independently of saved UTF-8 data."""
import builtins
import sys


def console_print(*values, sep=" ", end="\n", file=None, flush=False):
    stream = sys.stdout if file is None else file
    encoding = getattr(stream, "encoding", None)
    if encoding:
        def safe(text):
            return str(text).encode(encoding, errors="backslashreplace").decode(encoding)

        values = tuple(map(safe, values))
        sep = safe(sep) if sep is not None else None
        end = safe(end) if end is not None else None
    builtins.print(*values, sep=sep, end=end, file=stream, flush=flush)
