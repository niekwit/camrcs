"""Storage services (RCS and RDV) and remote paths"""

import logging
import shlex
import subprocess
import sys


HOSTS = {"RDV": "rdv.uis.cam.ac.uk", "RCS": "rcs.uis.cam.ac.uk"}


def service(project_dir):
    """Storage service (RDV or RCS) that holds project_dir, or None if it is neither"""
    if type(project_dir) == str:
        for name in HOSTS:
            if project_dir.startswith(f"/{name.lower()}/"):
                return name

    return None


def remote_host(project_dir):
    """Returns login address of the storage service that holds project_dir"""
    name = service(project_dir)
    if name is None:
        logging.error(f"project_dir ({project_dir}) should start with /rdv/ or /rcs/!")
        sys.exit(1)

    return HOSTS[name]


def remote_path_is_file(remote_path):
    """Checks if a remote path is a regular file (requires a separate RCS login)"""
    logging.info(f"Checking if {remote_path} is a file...")
    result = subprocess.run(
        f"rsync --list-only -s {shlex.quote(remote_path)}",
        shell=True,
        executable="/bin/bash",
        stdout=subprocess.PIPE,
        universal_newlines=True,
    )
    if result.returncode != 0:
        logging.error(f"Could not list {remote_path}")
        sys.exit(1)

    # last line, as any login message is printed before the listing
    return result.stdout.strip().splitlines()[-1].startswith("-")
