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


def publish_wav(path, audio, rate):
    """Flush a hidden mono capture before publishing a new library entry."""
    from pathlib import Path
    import tempfile
    import wave

    folder = path.parent
    if folder.is_symlink():
        raise OSError(f'{folder.name} cannot be a shortcut')
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix='.sampi-') as temp:
        draft = Path(temp) / 'capture.wav'
        with draft.open('xb') as f:
            with wave.open(f, 'wb') as out:
                out.setparams((1, 2, rate, 0, 'NONE', ''))
                out.writeframes(memoryview(audio.astype('<i2', copy=False)))
            f.flush()
            os.fsync(f.fileno())
        candidate = path
        for suffix in range(2, 102):
            try:
                publish_new(draft, candidate)
                return candidate
            except FileExistsError:
                candidate = path.with_name(f'{path.stem}-{suffix}.wav')
        raise FileExistsError('Too many recordings with the same name')
