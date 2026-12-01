"""camrcs usage: total size of uploaded archives"""

import logging

from camrcs.data_csv import read_csv
from camrcs.disk_space import archive_bytes
from camrcs.utils import convert_bytes, setup_logging


def usage():
    """Print how much data has been uploaded (RCS and RDV together)"""
    setup_logging()
    csv = read_csv()

    # entries not uploaded yet are ignored
    uploaded = csv[csv["date_up"].notnull()]
    sizes = [archive_bytes(row) for _, row in uploaded.iterrows()]
    known = [size for size in sizes if size is not None]

    if len(known) < len(sizes):
        logging.warning(
            f"{len(sizes) - len(known)} uploaded entries have no archive size: they are not included"
        )
    logging.info(
        f"Total estimated size of all uploaded archives (RCS and RDV): {convert_bytes(sum(known))}"
    )
