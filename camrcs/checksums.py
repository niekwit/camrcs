"""MD5 sums of archives and their parts"""

import glob
import hashlib
import json
import logging
import os
import re
import sys
import time


def is_md5sum(value):
    """Checks if a value is an MD5 sum (32 hexadecimal characters)"""
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value) is not None


def md5(file):
    """Calculates MD5sum of input file"""
    hash_md5 = hashlib.md5()

    # open file in smaller chunks to avoid memory issues
    with open(file, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            hash_md5.update(chunk)

    return hash_md5.hexdigest()


def read_md5sum_file(file):
    """Reads md5sum file and returns md5sum hash"""
    with open(file) as f:
        md5sum = f.readline().split("  ")[0]

    return md5sum


def wait_for_md5sum_file(file, timeout=60):
    """Reads an md5sum file written by md5sum in the background, once it has finished"""
    # md5sum writes to a temporary file and moves it to file when it has finished
    end = time.monotonic() + timeout
    while not os.path.exists(file):
        if time.monotonic() > end:
            logging.error(f"md5sum did not write {file} within {timeout} seconds!")
            sys.exit(1)
        time.sleep(1)

    md5sum = read_md5sum_file(file)
    if not is_md5sum(md5sum):
        logging.error(f"{file} does not contain an md5sum!")
        sys.exit(1)

    return md5sum


def check_parts(archive, manifest_file):
    """Compares each part with the size and md5sum in the manifest, returns missing or incorrect parts"""
    with open(manifest_file) as f:
        expected = json.load(f)["parts"]

    # part names are used to build paths of files that may be removed
    for name in expected:
        if re.fullmatch("part-[a-z]+", name) is None:
            logging.error(f"{manifest_file} contains an invalid part name: {name}")
            sys.exit(1)

    # keyed on everything after the archive name, so a file such as part-aa.bak is kept apart
    found = {part[len(archive) + 1 :]: part for part in glob.glob(f"{archive}.part-*")}

    incorrect = []
    for name in sorted(set(expected) | set(found)):
        part = found.get(name, f"{archive}.{name}")
        if name not in found:
            logging.error(f"{part} is missing!")
        elif name not in expected:
            logging.error(f"{part} is not in the manifest!")
        elif os.path.getsize(part) != expected[name]["size"]:
            logging.error(f"{part} has the wrong size!")
        else:
            logging.info(f"Checking md5sum of {part}...")
            if md5(part) == expected[name]["md5"]:
                continue
            logging.error(f"{part} has the wrong md5sum!")
        incorrect.append(part)

    return incorrect


def part_md5sums(archive):
    """Calculates size and md5sum of each archive part, saving progress for a re-run"""
    cache_file = f"{archive}.part_md5sums.json"
    temp_file = f"{cache_file}.tmp"

    cache = {}
    if os.path.exists(cache_file):
        with open(cache_file) as f:
            cache = json.load(f)

    parts = {}
    for part in sorted(glob.glob(f"{archive}.part-*")):
        name = part.split(".")[-1]
        info = os.stat(part)
        size, modified = info.st_size, info.st_mtime_ns

        # size and time of last modification rule out a part that was created again
        cached = cache.get(name, {})
        if cached.get("size") == size and cached.get("modified") == modified:
            logging.info(f"Using saved md5sum for {part}...")
            continue

        logging.info(f"Calculating md5sum for {part}...")
        cache[name] = {"size": size, "modified": modified, "md5": md5(part)}

        # atomic, as camrcs can be cancelled at any time
        with open(temp_file, "w") as f:
            json.dump(cache, f, indent=2)
        os.replace(temp_file, cache_file)

    for part in sorted(glob.glob(f"{archive}.part-*")):
        name = part.split(".")[-1]
        parts[name] = {"size": cache[name]["size"], "md5": cache[name]["md5"]}

    return parts
