"""Raw UTF-8 snapshots and conditional writes for cooperating local processes.

An external editor outside this lock cannot be given atomic conditional
replacement by os.replace. Submit a diff for such human-owned documents.
"""
from contextlib import contextmanager
import hashlib
from functools import wraps
import sys
import os
from pathlib import Path
import stat
import tempfile
import difflib


def sha256_file(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _regular(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise RuntimeError("CAS 409 Conflict: target is not a single ordinary file")
    return True


def digest_or_missing(path: Path) -> str:
    return sha256_file(path) if _regular(path) else "missing"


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


def snapshot(path: Path, fallback: str = "", expected: str = "") -> tuple[str, str]:
    if _regular(path):
        data = path.read_bytes()
        text, digest = data.decode("utf-8-sig"), hashlib.sha256(data).hexdigest()
    else:
        text, digest = fallback, "missing"
    if expected and expected.lower() != digest:
        raise RuntimeError("CAS 409 Conflict: stale snapshot")
    return text, digest


@contextmanager
def writer_lock(path: Path, *, suffix: str = "writer-lock"):
    """Advisory lock. Keep the lock inode stable even if a waiter already opened it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(f".{path.name}.{suffix}")
    _regular(lock)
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


def atomic_write(path: Path, content: str | bytes, expected_sha256: str) -> str:
    """Compare with the digest captured at read time. Never promote a late snapshot."""
    path = Path(path)
    data = content.encode("utf-8") if isinstance(content, str) else content
    proposed = hashlib.sha256(data).hexdigest()
    return _commit(path, expected_sha256, proposed, lambda stream: stream.write(data))


def report_conflicts(main):
    """Translate a compare-and-set failure without suppressing unrelated runtime errors."""
    @wraps(main)
    def guarded(*args, **kwargs):
        try:
            return main(*args, **kwargs)
        except RuntimeError as exc:
            if not str(exc).startswith("CAS 409"):
                raise
            print("CAS 409: destination is modified, occupied or redirected", file=sys.stderr)
            return 49
    return guarded


def create_once(path: Path, content: str | bytes) -> str:
    """Create a generated artifact. An identical retry is safe, an edit is a conflict."""
    data = content.encode("utf-8") if isinstance(content, str) else content
    return _commit(Path(path), "missing", hashlib.sha256(data).hexdigest(),
                   lambda stream: stream.write(data), deduplicate=True)


def copy_frozen(source: Path, target: Path, sha256: str) -> str:
    """Install verified bytes once. A different object with the same name is a conflict."""
    import shutil
    if not isinstance(sha256, str) or len(sha256) != 64:
        raise ValueError("expected the verified source digest")

    def stage(stream):
        with source.open("rb") as reader:
            shutil.copyfileobj(reader, stream, length=1024 * 1024)
        stream.flush()
        if sha256_file(Path(stream.name)) != sha256:
            raise RuntimeError("CAS 409 Conflict: source changed during copy")

    return _commit(target, "missing", sha256, stage, deduplicate=True)


def _commit(path, expected_sha256, proposed, stage, *, deduplicate=False):
    tmp = None
    with writer_lock(path, suffix="commit-lock"):
        current = digest_or_missing(path)
        if deduplicate and current == proposed:
            return proposed
        if current != expected_sha256:
            raise RuntimeError("CAS 409 Conflict: stale snapshot")
        if expected_sha256 == proposed:
            return proposed
        try:
            with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False) as stream:
                tmp = Path(stream.name)
                stage(stream)
                stream.flush()
                os.fsync(stream.fileno())
            if expected_sha256 == "missing":
                try:
                    # Atomic create-if-absent; never silently replace an intervening file.
                    if os.name == "nt":
                        os.rename(tmp, path)
                    else:
                        os.link(tmp, path)
                        tmp.unlink()
                except FileExistsError as exc:
                    raise RuntimeError("CAS 409 Conflict: target already exists") from exc
            else:
                if os.name != "nt":
                    tmp.chmod(stat.S_IMODE(path.stat().st_mode))
                if digest_or_missing(path) != expected_sha256:
                    raise RuntimeError("CAS 409 Conflict: changed during write")
                os.replace(tmp, path)
            if os.name != "nt":
                dfd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            if digest_or_missing(path) != proposed:
                raise RuntimeError("CAS 409 Conflict: target changed after commit")
            return proposed
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)


def write_revision(path: Path, text: str, expected: str) -> str:
    """Keep BOM and every unmodified line, including mixed line endings."""
    old = path.read_bytes() if _regular(path) else b""
    return atomic_write(path, render_revision(old, text), expected)
