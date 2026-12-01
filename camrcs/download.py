"""camrcs down: retrieve and unpack an archive"""

from datetime import datetime
import logging
import os
import shlex
import sys
import timeit

import pandas as pd

from camrcs.checksums import check_parts, md5
from camrcs.data_csv import read_csv, update_csv
from camrcs.disk_space import archive_bytes, has_space
from camrcs.remote import remote_host, remote_path_is_file, service
from camrcs.single_part_bug import has_single_part_bug
from camrcs.utils import (
    archive_parts,
    parts_pattern,
    run,
    setup_logging,
    total_run_time,
)


def rsync_escape(name):
    """Escapes the characters that rsync filter patterns treat as wildcards"""
    return "".join(f"\\{c}" if c in "[]*?\\" else c for c in name)


def down(keep, target, space_check=True, dry_run=False):
    """Retrieve data from RDV or RCS"""
    setup_logging()
    # start run timer
    start = timeit.default_timer()

    # open data.csv
    csv = read_csv()

    # select row with relevant information
    if target not in csv.index:
        logging.error(f"Entry {target} is not in data.csv: camrcs status lists the ids")
        sys.exit(1)
    row = csv.loc[target]
    if pd.isna(row["date_up"]):
        logging.error(f"Entry {target} has not been uploaded yet")
        sys.exit(1)

    # get info
    crsid = row["crsid"]
    project_dir = row["project_dir"]
    target_dir = row["target_dir"]
    download_dir = row["download_dir"]
    remote_dest_dir = row["remote_dest_dir"]
    md5sum_up = row["md5sum_up"]

    logging.info(
        f"Retrieving archive {os.path.join(project_dir,remote_dest_dir)} from {service(project_dir)}..."
    )

    # perform some checks
    if type(download_dir) != str:
        logging.error("download_dir is not a valid path (no value in data.csv?)...")
        sys.exit()

    # the parts, then the unpacked tar file and its extracted files each take about
    # the archive size or more, and --keep also keeps the archive
    if space_check:
        archive_size = archive_bytes(row)
        if archive_size is None:
            logging.warning(
                "archive_size not in data.csv: free disk space cannot be checked..."
            )
        else:
            # parts retrieved by an earlier run already take up their space
            archive = os.path.join(
                download_dir, f"{os.path.basename(target_dir)}.tar.gz"
            )
            present = sum(os.path.getsize(part) for part in archive_parts(archive))
            needed = max((3 if keep else 2) * archive_size - present, 0)
            if not has_space(download_dir, needed, "retrieving the archive"):
                sys.exit(1)

    # create rsync command
    archive_name = f"{os.path.basename(target_dir)}.tar.gz"
    remote_dir = f"{crsid}@{remote_host(project_dir)}:{os.path.join(project_dir,remote_dest_dir)}"
    single_part_bug = has_single_part_bug(row.get("version"))
    if single_part_bug and dry_run:
        logging.info(
            "Dry run: not checking if remote_dest_dir is a file (single-part upload bug), as this needs a login..."
        )
    if single_part_bug and not dry_run and remote_path_is_file(remote_dir):
        logging.warning(
            "remote_dest_dir is a file: it is the only part of the archive (see single-part upload bug)..."
        )
        # restore the name of the part, as it was lost on upload
        os.makedirs(download_dir, exist_ok=True)
        part = os.path.join(download_dir, f"{archive_name}.part-aa")
        rsync = f"rsync -v -h -s {shlex.quote(remote_dir)} {shlex.quote(part)}"
    else:
        # the manifest of an RDV upload is retrieved too, to check each part
        # -t: on a run again, parts that were retrieved correctly are skipped
        # -s: the server does not split remote paths with spaces
        name = rsync_escape(archive_name)
        rsync = (
            f"rsync -v -h -s -r -t --include={shlex.quote(f'{name}.part-*')} "
            f"--include={shlex.quote(f'{name}.manifest.json')} --exclude='*' "
            f"{shlex.quote(f'{remote_dir}/')} {shlex.quote(f'{download_dir}/')}"
        )

    # concatenate each part in a for loop and delete each part as you go
    # this will prevent the need for a large amount of disk space
    archive = os.path.join(download_dir, archive_name)
    cat = f'for f in {parts_pattern(archive)}; do cat "$f" >> {shlex.quote(archive)}; rm "$f"; done'

    # unzipping/unpacking in seperate commands
    # https://superuser.com/questions/841865/extracting-a-tar-gz-file-returns-this-does-not-look-like-a-tar-archive
    unzip_archive = os.path.basename(archive.replace(".gz", ""))
    pigz = "pigz -dk" if keep else "pigz -d"
    unzip_archive = shlex.quote(unzip_archive)
    untar = f"{pigz} {shlex.quote(archive)} ; cd {shlex.quote(download_dir)}; tar -xvf {unzip_archive}; rm {unzip_archive}"

    if dry_run:
        for command in [rsync, cat, untar]:
            logging.info(f"Dry run, would run: {command}")
        logging.info("Dry run: nothing was retrieved, and data.csv was not changed")
        return

    logging.info(f"Running command: {rsync}")

    if run(rsync):
        date_down = str(datetime.now().astimezone())

    if not archive_parts(archive):
        logging.error(f"No archive parts were retrieved from {remote_dir}!")
        sys.exit(1)

    # check each part before any of them is removed, so only incorrect parts are retrieved again
    manifest_file = f"{archive}.manifest.json"
    if os.path.exists(manifest_file):
        logging.info("Checking archive parts against the manifest...")
        incorrect = check_parts(archive, manifest_file)
        if incorrect:
            for part in incorrect:
                if os.path.exists(part):
                    os.remove(part)
            logging.error(
                "Removed incorrect archive parts...\nRun camrcs again to retrieve them!"
            )
            sys.exit(1)
        os.remove(manifest_file)
    else:
        logging.warning(
            "No manifest (RCS upload, or before camrcs 0.11.0): archive parts cannot be checked separately..."
        )

    # the parts would otherwise be added to the archive of an earlier, failed run
    if os.path.exists(archive):
        logging.warning(f"Removing {archive} of an earlier run...")
        os.remove(archive)

    logging.info("Concatenating archive parts...")

    if run(cat):
        logging.info(f"Calculating md5sum for retrieved archive...")
        md5sum_down = md5(archive)
        logging.info("Done...")
        logging.info(f"Comparing md5sum of uploaded archive vs retrieved archive...")

    if md5sum_down == md5sum_up:
        logging.info("Retrieved archive correct...")

    else:
        logging.error(f"Retrieved archive incorrect...\nRun camrcs again!")
        sys.exit(1)

    logging.info("Unpacking retrieved archive...")
    logging.info(f"Running command: {untar}")

    if run(untar):
        # update csv with md5 hash/date
        update_csv(target, row, date_down=date_down, md5sum_down=md5sum_down)
        logging.info("Finished!")

    # display total run time
    total_run_time(start)
