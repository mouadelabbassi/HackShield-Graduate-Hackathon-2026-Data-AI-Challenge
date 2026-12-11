import errno
import os
import stat
from contextlib import contextmanager
from pathlib import Path


class UnsafeFileError(ValueError):
    pass


def windows_handle_path(descriptor: int) -> Path:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    get_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    get_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    get_path.restype = wintypes.DWORD
    handle = msvcrt.get_osfhandle(descriptor)
    size = get_path(handle, None, 0, 0)
    if not size:
        raise ctypes.WinError(ctypes.get_last_error())
    buffer = ctypes.create_unicode_buffer(size)
    length = get_path(handle, buffer, size, 0)
    if not length or length >= size:
        raise UnsafeFileError("The opened file location could not be verified.")
    name = buffer.value
    if name.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + name[8:])
    return Path(name.removeprefix("\\\\?\\"))


def open_descriptor(root: Path, path: Path) -> int:
    parts = path.relative_to(root).parts
    if not parts or ".." in parts:
        raise UnsafeFileError("Expected a file within the authorized directory.")
    if os.name == "nt":
        return os.open(path, os.O_RDONLY | os.O_BINARY)

    # Anchor each lookup to its open parent on POSIX, refusing symlinks along the way.
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(root, directory_flags)
    try:
        for part in parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        return os.open(parts[-1], flags, dir_fd=parent)
    finally:
        os.close(parent)


@contextmanager
def open_regular_file(root: Path, path: Path):
    if not path.is_relative_to(root):
        raise UnsafeFileError("File is outside the authorized directory.")
    # Check the opened file before reading any bytes, even if the path looked safe earlier.
    try:
        descriptor = open_descriptor(root, path)
    except OSError as error:
        if error.errno in {errno.ELOOP, errno.ENOTDIR, errno.EISDIR}:
            raise UnsafeFileError("A file path contains a link or is not a regular file.") from error
        if os.name == "nt" and path.is_dir():
            raise UnsafeFileError("Expected a regular file.") from error
        raise
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise UnsafeFileError("Expected a regular file with one filesystem link.")
        if os.name == "nt" and windows_handle_path(descriptor) != path:
            raise UnsafeFileError("The opened file location differs from the authorized path.")
        file = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with file:
        yield file, metadata
