"""Exclusive station/state ownership across server processes on this PC."""
from contextlib import ExitStack, contextmanager
import hashlib
import ipaddress
import os
from pathlib import Path
import socket
import tempfile


class StationInUse(RuntimeError):
    pass


def controller_addresses(host):
    try:
        return {str(ipaddress.ip_address(host))}
    except ValueError:
        return {str(ipaddress.ip_address(record[4][0])) for record in
                socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}


@contextmanager
def _lock(key):
    name = "mg400-chess-twin-" + hashlib.sha256(key.encode("utf-8")).hexdigest()
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.CreateMutexW(None, False, "Global\\" + name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            result = kernel.WaitForSingleObject(handle, 0)
            if result == 258:  # WAIT_TIMEOUT
                raise StationInUse(f"Another process owns {key}")
            if result not in (0, 128):  # WAIT_OBJECT_0 or WAIT_ABANDONED
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                yield
            finally:
                kernel.ReleaseMutex(handle)
        finally:
            kernel.CloseHandle(handle)
    else:
        import fcntl
        path = Path(tempfile.gettempdir()) / (name + ".lock")
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags, 0o600), "r+b") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise StationInUse(f"Another process owns {key}") from None
            # Closing a descriptor releases the kernel lock, including on process exit.
            yield


@contextmanager
def own_station(state_path, controller_host=None):
    keys = {"game file " + os.path.normcase(str(Path(state_path).resolve()))}
    if controller_host:
        keys.update("MG400 " + address for address in controller_addresses(controller_host))
    with ExitStack() as held:
        for key in sorted(keys):
            held.enter_context(_lock(key))
        yield
