"""Publish a completed file on the same filesystem."""
import os


def publish(temp, destination):
    with open(temp, 'rb') as stream:
        os.fsync(stream.fileno())
    os.replace(temp, destination)
    directory = os.open(destination.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
