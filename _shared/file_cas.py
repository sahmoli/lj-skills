"""Byte-exact compare-and-swap for cooperating workbench writers."""
from contextlib import contextmanager
import difflib
import hashlib
import os
from pathlib import Path


def render_revision(original: bytes, revised: str) -> bytes:
    """Carry original line endings and BOM through unchanged UTF-8 lines."""
    decoded = original.decode("utf-8-sig")
    old = decoded.splitlines(keepends=True)
    keys = [line.removesuffix("\n").removesuffix("\r") for line in old]
    new = revised.replace("\r\n", "\n").splitlines(keepends=True)
    endings = "\r\n" if "\r\n" in decoded else "\n"
    output = [line.replace("\n", endings) for line in new]
    matcher = difflib.SequenceMatcher(None, keys, [s.removesuffix("\n") for s in new], autojunk=False)
    for i, j, size in matcher.get_matching_blocks():
        for k in range(size):
            if old[i+k].endswith(("\r", "\n")) == new[j+k].endswith("\n"):
                output[j+k] = old[i+k]
    codec = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
    return "".join(output).encode(codec)


from corpus_schema import sha256_file


def snapshot(path: Path, fallback: str, expected: str = "") -> tuple[str, str]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        text, digest = fallback, "missing"
    else:
        text, digest = data.decode("utf-8-sig"), hashlib.sha256(data).hexdigest()
    if expected and expected.lower() != digest:
        raise RuntimeError(f"CAS 409 Conflict on {path}")
    return text, digest


def atomic_write(path: Path, content: str | bytes, expected_sha256: str) -> str:
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(f".{path.name}.cas-lock")
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise RuntimeError(f"CAS 409 Conflict on {path}: another writer") from exc
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False) as handle:
            tmp = Path(handle.name)
            data = content.encode("utf-8") if isinstance(content, str) else content
            handle.write(data)
        current = sha256_file(path) if path.exists() else "missing"
        if current != expected_sha256:
            raise RuntimeError(f"CAS 409 Conflict on {path}")
        os.replace(tmp, path)
        return hashlib.sha256(data).hexdigest()
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        lock.rmdir()


@contextmanager
def writer_lock(path):
    """OS-owned byte lock released even if an acquisition process is interrupted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(f".{path.name}.writer-lock")
    with lock.open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
