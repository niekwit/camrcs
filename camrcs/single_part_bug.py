"""Detection of archives affected by the single-part upload bug"""

from packaging.version import InvalidVersion, Version

from camrcs.disk_space import parse_size

# Uploads by earlier versions may have stored a single-part archive as a file
# named remote_dest_dir, instead of inside a directory of that name
SINGLE_PART_FIX_VERSION = Version("0.10.0")


def has_single_part_bug(upload_version):
    """Checks if a version from data.csv predates the single-part upload fix"""
    if type(upload_version) != str:  # no version recorded (older data.csv)
        return True

    try:
        return Version(upload_version) < SINGLE_PART_FIX_VERSION
    except InvalidVersion:  # not a version: assume it may be affected
        return True


def fits_in_one_part(row):
    """Checks if the archive of an entry in data.csv may consist of one part, if its sizes allow it"""
    chunk_units = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}

    try:
        chunk_size = row["chunk_size"]
        chunk = float(chunk_size[:-1]) * chunk_units[chunk_size[-1]]
    except (KeyError, TypeError, ValueError):  # chunk size not known
        return True

    try:
        size = int(row.get("archive_bytes"))
    except (TypeError, ValueError):
        try:
            # archive_size is rounded to one decimal, so it may be up to 0.05 smaller
            number, unit = row.get("archive_size").split()
            size = parse_size(f"{float(number) - 0.05} {unit}")
        except (AttributeError, ValueError):
            size = None
    if size is None:  # size not recorded or not known
        return True

    return size <= chunk
