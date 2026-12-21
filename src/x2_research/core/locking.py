import errno
import os
from contextlib import contextmanager


class LockBusy(Exception):
    pass


@contextmanager
def file_lock(path, *, blocking=True):
    """Hold a local cross-process lock until the file handle closes."""
    with path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
                fcntl.flock(lock.fileno(), flags)
        except OSError as exc:
            if not blocking and exc.errno in (errno.EACCES, errno.EAGAIN):
                raise LockBusy from None
            raise
        yield
