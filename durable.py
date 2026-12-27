"""Publish a completed file on the same filesystem."""
import errno
import os
import shutil


def publish(temp, destination):
    with open(temp, 'rb') as stream:
        os.fsync(stream.fileno())
    os.replace(temp, destination)
    directory = os.open(destination.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def remove_created(path, identity):
    """Clean up only our own copy, leaving any later replacement alone."""
    try:
        current = path.lstat()
        if (os.path.samestat(current, identity) and current.st_mtime_ns == identity.st_mtime_ns
                and current.st_size == identity.st_size):
            path.unlink()
    except FileNotFoundError:
        pass


def publish_new(source, destination):
    """Create without clobbering. FAT and exFAT can reject hard links."""
    try:
        os.link(source, destination)
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in (errno.EOPNOTSUPP, errno.ENOTSUP, errno.EPERM, errno.EACCES,
                             errno.EXDEV, errno.ENOSYS, errno.EINVAL, errno.EMLINK):
            raise
        # The exclusive open is essential. Checking for existence before writing
        # would silently overwrite a file created by another process in between.
        identity = None
        try:
            with source.open('rb') as src, destination.open('xb') as dst:
                try:
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())
                finally:
                    identity = os.fstat(dst.fileno())
        except BaseException:
            if identity is not None:
                remove_created(destination, identity)
            raise
        return identity
    return source.stat()
