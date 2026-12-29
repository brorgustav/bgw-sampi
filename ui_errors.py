"""Errors that can be handled without leaving an interactive menu."""
import subprocess
import wave
import zipfile

ERRORS = (ValueError, OSError, EOFError, wave.Error, zipfile.BadZipFile, RuntimeError)


def explain(error):
    if isinstance(error, subprocess.TimeoutExpired):
        return 'Device timed out. Check the connection and retry.'
    if isinstance(error, PermissionError):
        return 'Access denied. Check device or folder permissions.'
    if isinstance(error, zipfile.BadZipFile):
        return 'Invalid project. Open a previous backup.'
    return str(error) or 'Operation failed. Check the device or file.'
