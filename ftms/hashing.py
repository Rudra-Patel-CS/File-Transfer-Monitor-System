"""SHA-256 and MD5 in one pass."""
import hashlib
import os


class FileChanged(Exception):
    """The file was still being written while it was hashed."""


def hash_file(path, max_bytes=None):
    """Return (size, mtime, sha256, md5). Hashes are None for files above max_bytes."""
    before = os.stat(path)
    if max_bytes is not None and before.st_size > max_bytes:
        return before.st_size, before.st_mtime, None, None
    sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            sha.update(chunk)
            md5.update(chunk)
    after = os.stat(path)
    if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
        raise FileChanged(path)
    return after.st_size, after.st_mtime, sha.hexdigest(), md5.hexdigest()
