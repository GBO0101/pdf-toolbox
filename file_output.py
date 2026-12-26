"""Local cross-process output exclusion and single-file atomic replacement."""
from contextlib import contextmanager
import ctypes
import hashlib
import os
import tempfile


@contextmanager
def output_guard(path):
    key = hashlib.sha256(os.path.normcase(os.path.realpath(path)).encode("utf-8")).hexdigest()
    if os.name == "nt":
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        api.CreateMutexW.restype = ctypes.c_void_p
        api.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        api.WaitForSingleObject.restype = ctypes.c_uint32
        api.ReleaseMutex.argtypes = (ctypes.c_void_p,)
        api.CloseHandle.argtypes = (ctypes.c_void_p,)
        handle = api.CreateMutexW(None, False, "Global\\PDFToolboxOutput-" + key)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        acquired = False
        try:
            result = api.WaitForSingleObject(handle, 0)
            if result == 0x102:
                raise RuntimeError("輸出位置正在由另一個任務使用，請稍後重試")
            if result not in (0, 0x80):
                raise ctypes.WinError(ctypes.get_last_error())
            acquired = True
            yield
        finally:
            if acquired:
                api.ReleaseMutex(handle)
            api.CloseHandle(handle)
    else:
        import fcntl
        directory = os.path.join(tempfile.gettempdir(), "pdf-toolbox-locks")
        os.makedirs(directory, mode=0o700, exist_ok=True)
        with open(os.path.join(directory, key), "ab") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("輸出位置正在由另一個任務使用，請稍後重試") from error
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


@contextmanager
def atomic_output(output_path, suffix=None):
    absolute = os.path.abspath(output_path)
    with output_guard(absolute):
        descriptor, temporary = tempfile.mkstemp(
            prefix=".pdftoolbox-", suffix=os.path.splitext(absolute)[1] if suffix is None else suffix,
            dir=os.path.dirname(absolute))
        os.close(descriptor)
        try:
            yield temporary
            os.replace(temporary, absolute)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

