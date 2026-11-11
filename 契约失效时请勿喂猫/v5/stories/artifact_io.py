"""Bounded atomic replacement and read-only snapshots compatible with Windows."""
import os
import time
from pathlib import Path

REPLACE_RETRY_SECONDS = 3.0
REPLACE_INITIAL_DELAY = 0.025
OWNERSHIP_READ_RETRY_SECONDS = 3.0


def replace_with_retry(source, destination):
    return _permission_retry(lambda: os.replace(source, destination), REPLACE_RETRY_SECONDS)


def _permission_retry(operation, seconds):
    deadline = time.monotonic() + seconds
    delay = REPLACE_INITIAL_DELAY
    while True:
        try:
            return operation()
        except PermissionError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(delay, remaining))
            delay = min(delay * 2, 0.25)


def read_snapshot_bytes(path):
    """Read a complete old/new file using Windows share-delete access.

    The handle is closed before this returns; JSON decoding belongs to callers.
    Windows replacement may still race the open handle. This is observation
    support, not a substitute for writer-side retry.
    """
    path = Path(path)
    if os.name != 'nt':
        return path.read_bytes()
    import ctypes
    import msvcrt
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    # GENERIC_READ, FILE_SHARE_READ|WRITE|DELETE, OPEN_EXISTING, NORMAL.
    handle = create(str(path.resolve()), 0x80000000, 1 | 2 | 4, None, 3, 0x80, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        close(handle)
        raise
    # Ownership of handle transfers to fd, then to the file object.
    with os.fdopen(fd, 'rb') as stream:
        return stream.read()


def read_snapshot_text(path):
    return read_snapshot_bytes(path).decode('utf-8')


def read_ownership_text(path):
    return _permission_retry(lambda: read_snapshot_text(path), OWNERSHIP_READ_RETRY_SECONDS)
