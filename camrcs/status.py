"""camrcs status: what each entry in data.csv is waiting for"""

import pandas as pd

from camrcs.data_csv import read_csv
from camrcs.single_part_bug import fits_in_one_part, has_single_part_bug

NOT_UPLOADED = "not uploaded"
UPLOADED = "uploaded"
RETRIEVED = "retrieved"


def server(project_dir):
    """Storage service of project_dir, without stopping on an invalid one"""
    if type(project_dir) == str:
        if project_dir.startswith("/rdv"):
            return "RDV"
        if project_dir.startswith("/rcs"):
            return "RCS"

    return "?"


def entry_status(row):
    """Status of an entry, and a note on what to check"""
    if pd.isna(row["date_up"]):
        return NOT_UPLOADED, "camrcs up uploads it"

    status = UPLOADED if pd.isna(row.get("date_down")) else RETRIEVED
    note = ""

    # remote_dest_dir may be the archive itself: this needs checking on the server
    if has_single_part_bug(row.get("version")) and fits_in_one_part(
        row.get("archive_size"), row["chunk_size"]
    ):
        note = "may be stored as a single file"

    return status, note


def status_table(csv):
    """One row per entry in data.csv, with its status"""
    rows = []
    for index, row in csv.iterrows():
        status, note = entry_status(row)
        date = row["date_down"] if status == RETRIEVED else row["date_up"]
        rows.append(
            {
                "id": index,
                "status": status,
                "date": date[:10] if type(date) == str else "",
                "server": server(row["project_dir"]),
                "size": row.get("archive_size") if status != NOT_UPLOADED else "",
                "target_dir": row["target_dir"],
                "note": note,
            }
        )

    return pd.DataFrame(rows).fillna("")


def format_table(table):
    """Table as text, with left-aligned columns"""
    table = table.astype(str)
    widths = {c: max(len(c), table[c].str.len().max()) for c in table.columns}
    lines = [[c.ljust(widths[c]) for c in table.columns]]
    for _, row in table.iterrows():
        lines.append([row[c].ljust(widths[c]) for c in table.columns])

    return "\n".join("  ".join(line).rstrip() for line in lines)


def status():
    """Print the status of each entry in data.csv"""
    csv = read_csv()
    if csv.empty:
        print("data.csv has no entries")
        return

    table = status_table(csv)
    print(format_table(table))

    counts = table["status"].value_counts()
    summary = ", ".join(
        f"{counts.get(s, 0)} {s}" for s in [NOT_UPLOADED, UPLOADED, RETRIEVED]
    )
    single = table["note"].str.contains("single file").sum()
    print(f"\n{len(table)} entries: {summary}")
    if single:
        print(
            f"{single} may be stored as a single file (single-part upload bug): "
            "check these on the server"
        )
