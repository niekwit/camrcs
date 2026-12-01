"""Checks for free disk space before an archive is created or retrieved"""

import logging
import os
import shutil

from camrcs.utils import convert_bytes


def dir_size(path):
    """Calculates the total size of the files in a directory, without following links"""
    size = 0
    for root, dirs, files in os.walk(path):
        for name in files:
            size += os.lstat(os.path.join(root, name)).st_size

    return size


def parse_size(size):
    """Converts a size from data.csv (e.g. 78.1 GB) to bytes, or None if it is not known"""
    units = {"bytes": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}
    try:
        number, unit = size.split()
        return float(number) * units[unit]
    except (AttributeError, KeyError, ValueError):
        return None


def archive_bytes(row):
    """Size of the archive of an entry in data.csv in bytes, or None if it is not known

    archive_bytes is exact; entries uploaded before camrcs 0.12.0 only have archive_size,
    which is rounded to one decimal
    """
    try:
        return int(row.get("archive_bytes"))
    except (TypeError, ValueError):
        return parse_size(row.get("archive_size"))


def free_space(path):
    """Free disk space for path, which does not have to exist yet"""
    path = os.path.abspath(path)
    while not os.path.exists(path):
        path = os.path.dirname(path)

    return shutil.disk_usage(path).free


def has_space(path, needed, what):
    """Checks if path has the space needed for what, and logs an error if not"""
    free = free_space(path)
    if free >= needed:
        logging.info(
            f"Free disk space in {path}: {convert_bytes(free)}, "
            f"about {convert_bytes(needed)} needed for {what}"
        )
        return True

    logging.error(
        f"Not enough disk space for {what} in {path}: "
        f"about {convert_bytes(needed)} needed, {convert_bytes(free)} free"
    )
    logging.error("Free up space, or skip this check with --no-space-check")

    return False
