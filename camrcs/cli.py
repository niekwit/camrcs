"""Command line parser"""

import argparse
import logging

from camrcs import VERSION, data_csv
from camrcs.download import down
from camrcs.manifest import rcs_manifest
from camrcs.status import status
from camrcs.upload import up
from camrcs.usage import usage


def main():
    parser = argparse.ArgumentParser(
        description="Management of data backups to/from Cambridge University Research DataVault (RDV) and Research Cold Storage (RCS)"
    )
    subparsers = parser.add_subparsers(dest="command")

    # the location of data.csv, for each command that uses it
    data_parser = argparse.ArgumentParser(add_help=False)
    data_parser.add_argument(
        "-d",
        "--data",
        metavar="PATH",
        help="data.csv to use, or the directory containing it "
        "(default: data.csv in the current directory). "
        "Log files are written to logs/ next to it.",
    )

    # init
    subparsers.add_parser(
        "init", parents=[data_parser], help="Create an empty data.csv"
    )

    # up
    up_parser = subparsers.add_parser(
        "up", parents=[data_parser], help="Upload data to RDV (or RCS)"
    )
    up_parser.add_argument(
        "-k",
        "--keep",
        action="store_true",
        help="Keep split archive files of target dir",
    )
    up_parser.add_argument(
        "-c",
        "--csv",
        action="store_true",
        help="Create an empty data.csv (deprecated: use camrcs init)",
    )
    up_parser.add_argument(
        "--no-space-check",
        action="store_true",
        help="Do not check for free disk space in temp_path before creating an archive",
    )
    up_parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="Run the checks and print the commands without running them. "
        "Nothing is created, uploaded or changed, apart from the log file.",
    )

    # down
    down_parser = subparsers.add_parser(
        "down", parents=[data_parser], help="Retrieve data from RDV or RCS"
    )
    down_parser.add_argument(
        "-k",
        "--keep",
        action="store_true",
        help="Keep retrieved compressed archive after unpacking",
    )
    down_parser.add_argument(
        "-t",
        "--target",
        type=int,
        required=True,
        help="Target archive (id) to retrieve",
    )
    down_parser.add_argument(
        "--no-space-check",
        action="store_true",
        help="Do not check for free disk space in download_dir before retrieving",
    )
    down_parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="Run the checks and print the commands without running them. "
        "Nothing is retrieved or changed, apart from the log file.",
    )

    # usage
    subparsers.add_parser(
        "usage",
        parents=[data_parser],
        help="Print how much data has been uploaded to RDV and RCS. "
        "Calculated from data.csv, not by connecting to the server.",
    )

    # status
    subparsers.add_parser(
        "status",
        parents=[data_parser],
        help="List the entries in data.csv: not uploaded, uploaded or retrieved. "
        "Calculated from data.csv, not by connecting to the server.",
    )

    # manifest
    subparsers.add_parser(
        "manifest",
        parents=[data_parser],
        help="Create rcs_manifest.json with all entries uploaded to RCS. "
        "Calculated from data.csv, not by connecting to the server.",
    )

    # version
    subparsers.add_parser("version", help="Print version and quit")

    args = parser.parse_args()

    if getattr(args, "data", None):
        data_csv.set_csv_file(args.data)

    if args.command == "init":
        data_csv.init()
    elif args.command == "up" and args.csv and args.dry_run:
        up_parser.error("--csv cannot be used with --dry-run")
    elif args.command == "up" and args.csv:
        logging.warning("camrcs up --csv is deprecated: use camrcs init")
        data_csv.init()
    elif args.command == "up":
        up(args.keep, not args.no_space_check, args.dry_run)
    elif args.command == "down":
        down(args.keep, args.target, not args.no_space_check, args.dry_run)
    elif args.command == "usage":
        usage()
    elif args.command == "status":
        status()
    elif args.command == "manifest":
        rcs_manifest()
    elif args.command == "version":
        print(f"camrcs v{VERSION}")
    else:
        parser.print_help()
