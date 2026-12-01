import hashlib
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

import camrcs
from camrcs import (
    checksums,
    data_csv,
    disk_space,
    manifest,
    remote,
    single_part_bug,
    status,
    upload,
)
from camrcs import cli, utils
from camrcs import download as download_module

MD5 = hashlib.md5(b"archive").hexdigest()

# does not compress, so archives of it consist of several 1K parts
DATA = os.urandom(5000)

HEADER = "id,crsid,project_dir,date_up,date_down,temp_path,target_dir,remote_dest_dir,chunk_size,exclude_dir,md5sum_up,md5sum_down,archive_size,download_dir,version"


@pytest.mark.parametrize(
    "project_dir, host",
    [
        ("/rdv/project/abc", "rdv.uis.cam.ac.uk"),
        ("/rcs/project/abc", "rcs.uis.cam.ac.uk"),
    ],
)
def test_remote_host(project_dir, host):
    assert remote.remote_host(project_dir) == host


@pytest.mark.parametrize(
    "project_dir", ["/data/project/abc", "/rdvx/project/abc", "/rcs", "rdv/project/abc"]
)
def test_remote_host_unknown_project_dir(project_dir):
    with pytest.raises(SystemExit):
        remote.remote_host(project_dir)


@pytest.mark.parametrize(
    "version, expected",
    [
        ("0.7", True),
        ("0.8.0", True),
        ("0.9.0", True),
        ("0.10.0", False),
        ("0.11.0", False),
        ("0.12.0rc1", False),
        ("0.12.0.dev0", False),
        ("0.9.0rc1", True),
        ("unknown", True),
        (float("nan"), True),
        (None, True),
    ],
)
def test_has_single_part_bug(version, expected):
    assert single_part_bug.has_single_part_bug(version) == expected


@pytest.mark.parametrize(
    "listing, expected",
    [
        ("-rw-r--r--  978,000,000 2026/06/16 14:23:00 Hudson\n", True),
        ("drwxr-sr-x  4,096 2026/06/16 14:23:00 Hudson\n", False),
        ("Welcome to the server\n-rw-r--r--  1 2026/06/16 14:23:00 Hudson\n", True),
    ],
)
def test_remote_path_is_file(monkeypatch, listing, expected):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=listing),
    )
    assert remote.remote_path_is_file("nw416@host:/path") == expected


def write_upload_csv(path, names):
    """Writes data.csv with entries that have not been uploaded yet, each with a split archive"""
    temp_path = path / "tmp"
    temp_path.mkdir()
    rows = [HEADER]
    for index, name in enumerate(names, start=1):
        (path / name).mkdir()
        for suffix in ["part-aa", "split.done"]:
            (temp_path / f"{name}.tar.gz.{suffix}").touch()
        (temp_path / f"{name}.tar.gz.md5sum").write_text(MD5)
        rows.append(
            f"{index},nw416,/rdv/project/abc,,,{temp_path}/,{path / name},ngsdata/{name},1G,,,,,,"
        )
    (path / "data.csv").write_text("\n".join(rows) + "\n")

    return temp_path


@pytest.fixture
def upload_dir(tmp_path, monkeypatch):
    """Runs camrcs in a temporary directory, without any transfers"""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(data_csv, "csv_file", str(tmp_path / "data.csv"))
    monkeypatch.setattr("builtins.input", lambda *args: "")
    run = upload.run
    commands = []

    def run_without_transfer(command, message=None):
        commands.append(command)
        return True if command.startswith("rsync") else run(command, message)

    monkeypatch.setattr(upload, "run", run_without_transfer)

    return SimpleNamespace(path=tmp_path, commands=commands)


def test_up_records_upload_in_empty_columns(upload_dir):
    # pandas>=3 does not allow strings to be written to columns read as floats
    write_upload_csv(upload_dir.path, ["exp1"])
    upload.up(False)

    row = pd.read_csv("data.csv").iloc[0]
    assert row["md5sum_up"] == MD5
    assert row["version"] == camrcs.VERSION
    assert isinstance(row["date_up"], str)


def test_up_uses_trailing_slash(upload_dir):
    write_upload_csv(upload_dir.path, ["exp1"])
    upload.up(False)

    rsync = next(c for c in upload_dir.commands if c.startswith("rsync"))
    assert rsync.endswith("nw416@rdv.uis.cam.ac.uk:/rdv/project/abc/ngsdata/exp1/")


def test_up_removes_archives_of_all_entries(upload_dir):
    temp_path = write_upload_csv(upload_dir.path, ["exp1", "exp2"])
    upload.up(False)

    assert list(temp_path.iterdir()) == []


def test_up_keep(upload_dir):
    temp_path = write_upload_csv(upload_dir.path, ["exp1", "exp2"])
    upload.up(True)

    assert len(list(temp_path.iterdir())) == 10  # including manifests and md5sums


def rows(path):
    return pd.read_csv(path / "data.csv").set_index("id")


def test_update_csv_keeps_changes_made_during_run(upload_dir, monkeypatch):
    write_upload_csv(upload_dir.path, ["exp1"])
    run_without_transfer = upload.run

    def edit_during_transfer(command, message=None):
        if command.startswith("rsync"):
            with open("data.csv", "a") as f:
                f.write("2,nw416,/rdv/project/abc,,,/tmp/,/added,added,1G,,,,,,\n")
        return run_without_transfer(command, message)

    monkeypatch.setattr(upload, "run", edit_during_transfer)
    upload.up(False)

    csv = rows(upload_dir.path)
    assert csv.loc[2, "target_dir"] == "/added"
    assert csv.loc[1, "md5sum_up"] == MD5


def test_update_csv_keeps_backup_and_no_temporary_file(upload_dir):
    write_upload_csv(upload_dir.path, ["exp1"])
    before = (upload_dir.path / "data.csv").read_text()
    assert data_csv.update_csv(1, data_csv.read_csv().loc[1], md5sum_up="def")

    assert (upload_dir.path / "data.csv.bak").read_text() == before
    assert not (upload_dir.path / "data.csv.tmp").exists()
    assert rows(upload_dir.path).loc[1, "md5sum_up"] == "def"


def test_update_csv_leaves_data_csv_intact_on_failure(upload_dir, monkeypatch):
    write_upload_csv(upload_dir.path, ["exp1"])
    before = (upload_dir.path / "data.csv").read_text()

    def fail(*args):
        raise OSError

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        data_csv.update_csv(1, data_csv.read_csv().loc[1], md5sum_up="def")

    assert (upload_dir.path / "data.csv").read_text() == before


def test_update_csv_adds_missing_column(upload_dir):
    # data.csv created with older version of camrcs
    (upload_dir.path / "data.csv").write_text(
        "id,project_dir,target_dir,remote_dest_dir\n1,/rdv/p,/d/exp,x\n"
    )
    data_csv.update_csv(1, data_csv.read_csv().loc[1], version="0.10.0")

    assert rows(upload_dir.path).loc[1, "version"] == "0.10.0"


def test_up_uploads_manifest_to_rdv(upload_dir):
    temp_path = write_upload_csv(upload_dir.path, ["exp1"])
    (temp_path / "exp1.tar.gz.part-aa").write_text("data")
    upload.up(True)

    manifest_file = temp_path / "exp1.tar.gz.manifest.json"
    manifest = json.loads(manifest_file.read_text())
    assert manifest["id"] == 1
    assert manifest["archive"] == "exp1.tar.gz"
    assert manifest["md5sum_up"] == MD5
    assert manifest["camrcs_version"] == camrcs.VERSION
    assert manifest["parts"] == {
        "part-aa": {"size": 4, "md5": hashlib.md5(b"data").hexdigest()}
    }

    rsync = next(c for c in upload_dir.commands if c.startswith("rsync"))
    assert str(manifest_file) in rsync


def test_up_does_not_write_manifest_for_rcs(upload_dir):
    temp_path = write_upload_csv(upload_dir.path, ["exp1"])
    csv_file = upload_dir.path / "data.csv"
    csv_file.write_text(csv_file.read_text().replace("/rdv/", "/rcs/"))
    upload.up(True)

    assert not (temp_path / "exp1.tar.gz.manifest.json").exists()


def test_manifest_contains_uploaded_rcs_entries(upload_dir):
    (upload_dir.path / "data.csv").write_text(
        "\n".join(
            [
                HEADER,
                "1,nw416,/rcs/p,2026,,/t/,/d/single,x,1G,,abc,,978.0 MB,,0.8.0",
                "2,nw416,/rcs/p,2026,,/t/,/d/multi,y,1G,,def,,5.0 GB,,0.9.0",
                "3,nw416,/rcs/p,2026,,/t/,/d/fixed,z,1G,,ghi,,978.0 MB,,0.10.0",
                "4,nw416,/rcs/p,2026,,/t/,/d/oldrow,o,1G,,jkl,,,,",
                "5,nw416,/rcs/p,,,/t/,/d/notup,n,1G,,,,,,",
                "6,nw416,/rdv/p,2026,,/t/,/d/rdv,r,1G,,mno,,1.0 GB,,0.10.0",
            ]
        )
        + "\n"
    )
    manifest.rcs_manifest()

    entries = json.loads((upload_dir.path / "rcs_manifest.json").read_text())
    assert [e["id"] for e in entries] == [1, 2, 3, 4]
    assert [e["may_be_stored_as_file"] for e in entries] == [True, False, False, True]
    assert entries[0]["archive"] == "single.tar.gz"
    assert entries[0]["md5sum_up"] == "abc"
    assert entries[3]["camrcs_version"] is None


@pytest.mark.parametrize(
    "archive_size, archive_bytes, chunk_size, expected",
    [
        ("1.1 GB", None, "1G", True),  # may be 1.06 GB, which fits in a 1G chunk
        ("1.2 GB", None, "1G", False),
        ("978.0 MB", None, "1G", True),
        ("203.2 GB", None, "300G", True),
        ("512.0 KB", None, "1M", True),
        (float("nan"), None, "1G", True),
        ("1.1 GB", "1100000000", "1G", False),  # exact size is used when recorded
        ("1.1 GB", "1050000000", "1G", True),
        ("1.1 GB", None, float("nan"), True),
    ],
)
def test_fits_in_one_part(archive_size, archive_bytes, chunk_size, expected):
    row = pd.Series(
        {
            "archive_size": archive_size,
            "archive_bytes": archive_bytes,
            "chunk_size": chunk_size,
        }
    )
    assert single_part_bug.fits_in_one_part(row) == expected


@pytest.mark.parametrize(
    "row, expected",
    [
        ({"archive_size": "1.1 GB", "archive_bytes": "1098765432"}, 1098765432),
        ({"archive_size": "1.1 GB", "archive_bytes": float("nan")}, 1.1e9),
        ({"archive_size": "1.1 GB"}, 1.1e9),  # data.csv without archive_bytes
        ({"archive_size": float("nan"), "archive_bytes": float("nan")}, None),
    ],
)
def test_archive_bytes(row, expected):
    assert disk_space.archive_bytes(pd.Series(row)) == expected


def test_update_csv_does_not_recreate_deleted_entry(upload_dir):
    write_upload_csv(upload_dir.path, ["exp1"])
    row = data_csv.read_csv().loc[1]
    (upload_dir.path / "data.csv").write_text(HEADER + "\n")

    assert not data_csv.update_csv(1, row, md5sum_up="def")
    assert (upload_dir.path / "data.csv").read_text() == HEADER + "\n"


@pytest.mark.parametrize("column", ["project_dir", "target_dir", "remote_dest_dir"])
def test_update_csv_does_not_update_changed_entry(upload_dir, column):
    write_upload_csv(upload_dir.path, ["exp1"])
    row = data_csv.read_csv().loc[1].copy()
    before = (upload_dir.path / "data.csv").read_text()
    row[column] = "/value/before/transfer"

    assert not data_csv.update_csv(1, row, md5sum_up="def")
    assert (upload_dir.path / "data.csv").read_text() == before


def test_up_keeps_archive_if_entry_changed_during_upload(upload_dir, monkeypatch):
    temp_path = write_upload_csv(upload_dir.path, ["exp1", "exp2"])
    run_without_transfer = upload.run

    def edit_during_transfer(command, message=None):
        if command.startswith("rsync") and "exp1" in command:
            csv_file = upload_dir.path / "data.csv"
            csv_file.write_text(
                csv_file.read_text().replace("ngsdata/exp1", "ngsdata/moved")
            )
        return run_without_transfer(command, message)

    monkeypatch.setattr(upload, "run", edit_during_transfer)
    upload.up(False)

    # the changed entry is not recorded or removed, the next entry continues as usual
    csv = rows(upload_dir.path)
    assert pd.isnull(csv.loc[1, "date_up"])
    assert csv.loc[1, "remote_dest_dir"] == "ngsdata/moved"
    assert isinstance(csv.loc[2, "date_up"], str)
    assert (temp_path / "exp1.tar.gz.part-aa").exists()
    assert not (temp_path / "exp2.tar.gz.part-aa").exists()


def test_up_asks_for_enter_directly_before_rsync(upload_dir, monkeypatch):
    # rsync can time out if the login does not directly follow pressing Enter
    write_upload_csv(upload_dir.path, ["exp1"])
    steps = []
    md5 = checksums.md5
    run_without_transfer = upload.run

    def record_md5(file):
        steps.append("md5")
        return md5(file)

    def record_rsync(command, message=None):
        if command.startswith("rsync"):
            steps.append("rsync")
        return run_without_transfer(command, message)

    monkeypatch.setattr(checksums, "md5", record_md5)
    monkeypatch.setattr(upload, "run", record_rsync)
    monkeypatch.setattr("builtins.input", lambda *args: steps.append("enter"))
    upload.up(False)

    assert steps == ["md5", "enter", "rsync"]


def split_archive(path, parts):
    archive = path / "exp1.tar.gz"
    for suffix, content in parts.items():
        (path / f"exp1.tar.gz.part-{suffix}").write_text(content)

    return str(archive)


def count_md5(monkeypatch):
    calculated = []
    md5 = checksums.md5

    def record_md5(file):
        calculated.append(file.split("-")[-1])
        return md5(file)

    monkeypatch.setattr(checksums, "md5", record_md5)

    return calculated


def test_part_md5sums_are_reused_after_cancelling(tmp_path, monkeypatch):
    archive = split_archive(tmp_path, {"aa": "first", "ab": "second", "ac": "third"})
    md5 = checksums.md5

    def cancel_on_second_part(file):
        if file.endswith("part-ab"):
            raise KeyboardInterrupt
        return md5(file)

    monkeypatch.setattr(checksums, "md5", cancel_on_second_part)
    with pytest.raises(KeyboardInterrupt):
        checksums.part_md5sums(archive)

    monkeypatch.setattr(checksums, "md5", md5)
    calculated = count_md5(monkeypatch)
    parts = checksums.part_md5sums(archive)

    assert calculated == ["ab", "ac"]
    assert parts == {
        "part-aa": {"size": 5, "md5": hashlib.md5(b"first").hexdigest()},
        "part-ab": {"size": 6, "md5": hashlib.md5(b"second").hexdigest()},
        "part-ac": {"size": 5, "md5": hashlib.md5(b"third").hexdigest()},
    }


def test_part_md5sums_not_calculated_again_when_complete(tmp_path, monkeypatch):
    archive = split_archive(tmp_path, {"aa": "first", "ab": "second"})
    first = checksums.part_md5sums(archive)
    calculated = count_md5(monkeypatch)

    assert checksums.part_md5sums(archive) == first
    assert calculated == []


def test_part_md5sums_ignores_saved_md5sum_of_recreated_part(tmp_path, monkeypatch):
    archive = split_archive(tmp_path, {"aa": "first"})
    checksums.part_md5sums(archive)

    # same size, so only the time of last modification shows the part is new
    part = tmp_path / "exp1.tar.gz.part-aa"
    part.write_text("other")
    info = part.stat()
    os.utime(part, ns=(info.st_atime_ns, info.st_mtime_ns + 1))

    parts = checksums.part_md5sums(archive)
    assert parts["part-aa"]["md5"] == hashlib.md5(b"other").hexdigest()


def test_up_does_not_upload_saved_md5sums_and_removes_them(upload_dir):
    temp_path = write_upload_csv(upload_dir.path, ["exp1"])
    upload.up(False)

    rsync = next(c for c in upload_dir.commands if c.startswith("rsync"))
    assert "part_md5sums" not in rsync
    assert list(temp_path.iterdir()) == []


def write_new_upload_csv(path, chunk_size="1K"):
    """Writes data.csv with one entry whose archive has not been created yet"""
    temp_path = path / "tmp"
    temp_path.mkdir()
    target_dir = path / "exp1"
    target_dir.mkdir()
    (target_dir / "data.txt").write_bytes(DATA)
    (path / "data.csv").write_text(
        f"{HEADER}\n1,nw416,/rdv/project/abc,,,{temp_path}/,{target_dir},ngsdata/exp1,{chunk_size},,,,,,\n"
    )

    return temp_path


def test_up_records_md5sum_of_created_archive(upload_dir):
    temp_path = write_new_upload_csv(upload_dir.path)
    upload.up(True)

    parts = sorted(temp_path.glob("exp1.tar.gz.part-*"))
    assert len(parts) > 1
    archive = b"".join(part.read_bytes() for part in parts)
    assert rows(upload_dir.path).loc[1, "md5sum_up"] == hashlib.md5(archive).hexdigest()


def test_up_records_archive_bytes(upload_dir):
    temp_path = write_new_upload_csv(upload_dir.path)
    upload.up(True)

    size = sum(part.stat().st_size for part in temp_path.glob("exp1.tar.gz.part-*"))
    row = rows(upload_dir.path).loc[1]
    assert row["archive_bytes"] == size
    assert row["archive_size"] == utils.convert_bytes(size)  # e.g. 5.1 KB


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any file")
def test_up_stops_if_tar_fails(upload_dir):
    # without pipefail only a failing split would stop the upload
    temp_path = write_new_upload_csv(upload_dir.path)
    unreadable = upload_dir.path / "exp1" / "unreadable.txt"
    unreadable.write_text("data")
    unreadable.chmod(0)

    with pytest.raises(SystemExit):
        upload.up(True)

    assert not (temp_path / "exp1.tar.gz.split.done").exists()
    assert not any(c.startswith("rsync") for c in upload_dir.commands)


def test_up_stops_if_chunk_size_is_missing(upload_dir):
    write_new_upload_csv(upload_dir.path, chunk_size="")

    with pytest.raises(ValueError):
        upload.up(True)


def test_up_stops_if_saved_md5sum_is_invalid(upload_dir):
    temp_path = write_upload_csv(upload_dir.path, ["exp1"])
    (temp_path / "exp1.tar.gz.md5sum").write_text("")

    with pytest.raises(SystemExit):
        upload.up(True)

    assert not any(c.startswith("rsync") for c in upload_dir.commands)


def test_wait_for_md5sum_file_waits_until_written(tmp_path, monkeypatch):
    md5sum_file = tmp_path / "md5sum.txt"

    def md5sum_finishes(seconds):
        md5sum_file.write_text(f"{MD5}  -\n")

    monkeypatch.setattr(checksums.time, "sleep", md5sum_finishes)

    assert checksums.wait_for_md5sum_file(str(md5sum_file)) == MD5


def test_wait_for_md5sum_file_stops_if_not_written(tmp_path, monkeypatch):
    monkeypatch.setattr(checksums.time, "sleep", lambda seconds: None)

    with pytest.raises(SystemExit):
        checksums.wait_for_md5sum_file(str(tmp_path / "md5sum.txt"), timeout=0)


@pytest.fixture
def download_dir(tmp_path, monkeypatch):
    """Runs camrcs down with an RDV upload of exp1 in a local directory"""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(data_csv, "csv_file", str(tmp_path / "data.csv"))

    # archive of exp1, split into parts on "RDV"
    data = tmp_path / "data" / "exp1"
    data.mkdir(parents=True)
    (data / "data.txt").write_bytes(DATA)
    remote = tmp_path / "rdv" / "ngsdata" / "exp1"
    remote.mkdir(parents=True)
    archive = remote / "exp1.tar.gz"
    subprocess.run(
        f"tar -c -C {data.parent} exp1 | gzip > {archive}", shell=True, check=True
    )
    md5sum_up = checksums.md5(str(archive))
    subprocess.run(
        f"split -b 1K {archive} {archive}.part- && rm {archive}", shell=True, check=True
    )
    manifest_file = remote / "exp1.tar.gz.manifest.json"
    manifest_file.write_text(
        json.dumps({"parts": checksums.part_md5sums(str(archive))})
    )
    (remote / "exp1.tar.gz.part_md5sums.json").unlink()

    download = tmp_path / "download"
    (tmp_path / "data.csv").write_text(
        f"{HEADER}\n1,nw416,/rdv/project/abc,2026,,/tmp/,/home/exp1,ngsdata/exp1,1K,,{md5sum_up},,,{download},0.11.1\n"
    )

    # retrieve from the local directory instead of RDV
    run = download_module.run

    def run_locally(command, message=None):
        command = command.replace(
            "nw416@rdv.uis.cam.ac.uk:/rdv/project/abc", str(tmp_path / "rdv")
        )
        return run(command, message)

    monkeypatch.setattr(download_module, "run", run_locally)

    return SimpleNamespace(path=tmp_path, remote=remote, download=download)


def test_down_checks_parts_and_unpacks(download_dir):
    download_module.down(False, 1)

    unpacked = download_dir.download / "exp1" / "data.txt"
    assert unpacked.read_bytes() == DATA
    assert list(download_dir.download.iterdir()) == [download_dir.download / "exp1"]
    csv = rows(download_dir.path)
    assert csv.loc[1, "md5sum_down"] == csv.loc[1, "md5sum_up"]


def test_down_removes_only_incorrect_parts(download_dir):
    # same size, so only the md5sum shows the part is incorrect
    part = download_dir.remote / "exp1.tar.gz.part-ab"
    part.write_bytes(bytes(len(part.read_bytes())))

    with pytest.raises(SystemExit):
        download_module.down(False, 1)

    retrieved = sorted(p.name for p in download_dir.download.iterdir())
    assert "exp1.tar.gz.part-aa" in retrieved
    assert "exp1.tar.gz.part-ab" not in retrieved
    assert "exp1.tar.gz" not in retrieved


def test_down_stops_if_part_is_missing(download_dir):
    (download_dir.remote / "exp1.tar.gz.part-ab").unlink()

    with pytest.raises(SystemExit):
        download_module.down(False, 1)

    assert not (download_dir.download / "exp1.tar.gz").exists()


def test_down_replaces_archive_of_earlier_run(download_dir):
    # an earlier run with an md5sum mismatch left its archive behind
    download_dir.download.mkdir()
    (download_dir.download / "exp1.tar.gz").write_text("incorrect archive")
    download_module.down(False, 1)

    unpacked = download_dir.download / "exp1" / "data.txt"
    assert unpacked.read_bytes() == DATA


def test_down_without_manifest(download_dir):
    # RCS uploads and uploads before camrcs 0.11.0 have no manifest
    (download_dir.remote / "exp1.tar.gz.manifest.json").unlink()
    download_module.down(False, 1)

    unpacked = download_dir.download / "exp1" / "data.txt"
    assert unpacked.read_bytes() == DATA


def test_down_stops_if_no_parts_are_retrieved(download_dir):
    for part in download_dir.remote.glob("exp1.tar.gz.part-*"):
        part.unlink()
    download_dir.download.mkdir()
    (download_dir.download / "exp1.tar.gz").write_text("archive of an earlier run")

    with pytest.raises(SystemExit):
        download_module.down(False, 1)

    assert (download_dir.download / "exp1.tar.gz").exists()


def test_down_retrieves_removed_parts_when_run_again(download_dir):
    part = download_dir.remote / "exp1.tar.gz.part-ab"
    correct = part.read_bytes()
    part.write_bytes(bytes(len(correct)))
    with pytest.raises(SystemExit):
        download_module.down(False, 1)

    part.write_bytes(correct)
    download_module.down(False, 1)

    unpacked = download_dir.download / "exp1" / "data.txt"
    assert unpacked.read_bytes() == DATA


def test_down_removes_file_that_is_not_a_part(download_dir):
    download_dir.download.mkdir()
    stray = download_dir.download / "exp1.tar.gz.part-aa.bak"
    stray.write_text("not a part")

    with pytest.raises(SystemExit):
        download_module.down(False, 1)

    assert not stray.exists()


def test_check_parts_rejects_invalid_part_name(tmp_path):
    victim = tmp_path / "victim"
    victim.write_text("keep")
    archive = tmp_path / "download" / "exp1.tar.gz"
    archive.parent.mkdir()
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(
        json.dumps({"parts": {"part-x/../../../victim": {"size": 4, "md5": MD5}}})
    )

    with pytest.raises(SystemExit):
        checksums.check_parts(str(archive), str(manifest_file))

    assert victim.exists()


def test_dir_size_does_not_follow_links(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "file").write_bytes(bytes(1000))
    (tmp_path / "link").symlink_to(tmp_path / "sub" / "file")

    assert disk_space.dir_size(str(tmp_path)) == 1000 + len(
        str(tmp_path / "sub" / "file")
    )


@pytest.mark.parametrize(
    "size, expected",
    [
        ("78.1 GB", 78.1e9),
        ("978.0 MB", 978.0e6),
        ("1.5 TB", 1.5e12),
        ("12.0 KB", 12.0e3),
        ("500.0 bytes", 500.0),
        (float("nan"), None),
        ("10G", None),
    ],
)
def test_parse_size(size, expected):
    assert disk_space.parse_size(size) == expected


def test_free_space_of_path_that_does_not_exist_yet(tmp_path):
    path = tmp_path / "not" / "created" / "yet"

    assert disk_space.free_space(str(path)) == disk_space.free_space(str(tmp_path))


def set_free_space(monkeypatch, free):
    monkeypatch.setattr(
        disk_space.shutil, "disk_usage", lambda path: SimpleNamespace(free=free)
    )


def test_up_skips_entry_without_space(upload_dir, monkeypatch):
    temp_path = write_new_upload_csv(upload_dir.path)
    set_free_space(monkeypatch, 1000)  # target_dir holds 5000 bytes
    upload.up(True)

    assert list(temp_path.iterdir()) == []
    assert not any(c.startswith("rsync") for c in upload_dir.commands)
    assert pd.isnull(rows(upload_dir.path).loc[1, "date_up"])


def test_up_without_space_check(upload_dir, monkeypatch):
    write_new_upload_csv(upload_dir.path)
    set_free_space(monkeypatch, 1000)
    upload.up(True, space_check=False)

    assert isinstance(rows(upload_dir.path).loc[1, "date_up"], str)


def test_up_does_not_check_space_for_archive_created_before(upload_dir, monkeypatch):
    write_upload_csv(upload_dir.path, ["exp1"])
    set_free_space(monkeypatch, 0)
    upload.up(True)

    assert isinstance(rows(upload_dir.path).loc[1, "date_up"], str)


def set_archive_size(archive_size):
    data_csv.update_csv(1, data_csv.read_csv().loc[1], archive_size=archive_size)


@pytest.mark.parametrize(
    "free, keep, retrieved",
    [
        (1.9e9, False, False),
        (2.1e9, False, True),
        (2.9e9, True, False),
        (3.1e9, True, True),
    ],
)
def test_down_checks_space(download_dir, monkeypatch, free, keep, retrieved):
    set_archive_size("1.0 GB")
    set_free_space(monkeypatch, free)

    if retrieved:
        download_module.down(keep, 1)
        assert (download_dir.download / "exp1" / "data.txt").read_bytes() == DATA
    else:
        with pytest.raises(SystemExit):
            download_module.down(keep, 1)
        assert not download_dir.download.exists()


def test_down_without_space_check(download_dir, monkeypatch):
    set_archive_size("1.0 GB")
    set_free_space(monkeypatch, 0)
    download_module.down(False, 1, space_check=False)

    assert (download_dir.download / "exp1" / "data.txt").read_bytes() == DATA


def test_has_space_logs_free_and_needed_space(tmp_path, monkeypatch, caplog):
    set_free_space(monkeypatch, 1.6e12)
    caplog.set_level("INFO")

    assert disk_space.has_space(str(tmp_path), 8.2e9, "the archive")
    assert (
        f"Free disk space in {tmp_path}: 1.6 TB, about 8.2 GB needed for the archive"
        in caplog.text
    )


def fail_if_called(*args, **kwargs):
    raise AssertionError("called during a dry run")


def test_up_dry_run_creates_and_changes_nothing(upload_dir, monkeypatch, caplog):
    temp_path = write_new_upload_csv(upload_dir.path)
    before = (upload_dir.path / "data.csv").read_text()
    monkeypatch.setattr("builtins.input", fail_if_called)
    caplog.set_level("INFO")
    upload.up(False, dry_run=True)

    assert upload_dir.commands == []
    assert list(temp_path.iterdir()) == []
    assert (upload_dir.path / "data.csv").read_text() == before
    assert "Dry run, would run: set -o pipefail; tar -vc" in caplog.text
    assert "Dry run, would run: rsync" in caplog.text
    assert f"Dry run, would remove the parts of {temp_path}/exp1.tar.gz" in caplog.text


def test_up_dry_run_with_archive_created_before(upload_dir, caplog):
    temp_path = write_upload_csv(upload_dir.path, ["exp1"])
    before = sorted(temp_path.iterdir())
    caplog.set_level("INFO")
    upload.up(False, dry_run=True)

    assert upload_dir.commands == []
    assert sorted(temp_path.iterdir()) == before  # no manifest or md5sums written
    assert f"{temp_path}/exp1.tar.gz.manifest.json nw416@rdv" in caplog.text
    assert pd.isnull(rows(upload_dir.path).loc[1, "date_up"])


def test_up_dry_run_checks_space(upload_dir, monkeypatch, caplog):
    write_new_upload_csv(upload_dir.path)
    set_free_space(monkeypatch, 1000)
    upload.up(False, dry_run=True)

    assert "Not enough disk space" in caplog.text
    assert "Dry run, would run" not in caplog.text


@pytest.mark.parametrize("version", ["0.11.1", "0.9.0"])
def test_down_dry_run_retrieves_and_changes_nothing(
    download_dir, monkeypatch, caplog, version
):
    data_csv.update_csv(1, data_csv.read_csv().loc[1], version=version)
    before = (download_dir.path / "data.csv").read_text()
    monkeypatch.setattr(download_module, "run", fail_if_called)
    monkeypatch.setattr(download_module, "remote_path_is_file", fail_if_called)
    caplog.set_level("INFO")
    download_module.down(False, 1, dry_run=True)

    assert not download_dir.download.exists()
    assert (download_dir.path / "data.csv").read_text() == before
    for command in ["rsync -v -h -s -r -t", "for f in ", "pigz -d "]:
        assert f"Dry run, would run: {command}" in caplog.text


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """A directory for data.csv, while camrcs runs from another directory"""
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")
    monkeypatch.setattr(data_csv, "csv_file", str(tmp_path / "cwd" / "data.csv"))
    data = tmp_path / "data"
    data.mkdir()

    return data


def camrcs_cli(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["camrcs", *args])
    cli.main()


def test_init_creates_empty_data_csv(data_dir, monkeypatch):
    monkeypatch.chdir(data_dir)
    monkeypatch.setattr(data_csv, "csv_file", str(data_dir / "data.csv"))
    camrcs_cli(monkeypatch, "init")

    assert (data_dir / "data.csv").read_text() == data_csv.HEADER + "\n"
    assert data_csv.read_csv().empty


@pytest.mark.parametrize("path", ["data", "data/data.csv", "data/backups.csv"])
def test_init_with_data(data_dir, monkeypatch, path):
    camrcs_cli(monkeypatch, "init", "--data", str(data_dir.parent / path))
    csv_file = data_dir.parent / path
    if csv_file.is_dir():
        csv_file = csv_file / "data.csv"

    assert csv_file.read_text() == data_csv.HEADER + "\n"
    assert data_csv.csv_file == str(csv_file)
    assert not (data_dir.parent / "cwd" / "data.csv").exists()


def test_init_does_not_overwrite_data_csv(data_dir, monkeypatch):
    (data_dir / "data.csv").write_text("keep")
    with pytest.raises(SystemExit):
        camrcs_cli(monkeypatch, "init", "-d", str(data_dir))

    assert (data_dir / "data.csv").read_text() == "keep"


def test_init_needs_existing_directory(data_dir, monkeypatch):
    with pytest.raises(SystemExit):
        camrcs_cli(monkeypatch, "init", "--data", str(data_dir / "new" / "data.csv"))

    assert not (data_dir / "new").exists()


def test_up_csv_is_deprecated_alias_of_init(data_dir, monkeypatch, caplog):
    camrcs_cli(monkeypatch, "up", "--csv", "--data", str(data_dir))

    assert (data_dir / "data.csv").read_text() == data_csv.HEADER + "\n"
    assert "deprecated: use camrcs init" in caplog.text


def test_missing_data_csv_is_reported(data_dir, caplog):
    with pytest.raises(SystemExit):
        data_csv.read_csv()

    assert "create it with camrcs init, or give its path with --data" in caplog.text


def test_usage_with_data_logs_next_to_data_csv(data_dir, monkeypatch, caplog):
    (data_dir / "data.csv").write_text(
        f"{HEADER}\n1,nw416,/rdv/project/abc,2026,,/tmp/,/home/exp1,ngsdata/exp1,1K,,{MD5},,1.5 GB,,0.11.1\n"
    )
    handlers = []
    monkeypatch.setattr(
        utils.logging,
        "basicConfig",
        lambda **kwargs: handlers.extend(kwargs["handlers"]),
    )
    caplog.set_level("INFO")
    camrcs_cli(monkeypatch, "usage", "--data", str(data_dir / "data.csv"))

    assert (
        "Total estimated size of all uploaded archives (RCS and RDV): 1.5 GB"
        in caplog.text
    )
    assert os.path.dirname(handlers[0].baseFilename) == str(data_dir / "logs")
    assert os.listdir(data_dir.parent / "cwd") == []


def test_manifest_with_data_is_written_next_to_data_csv(data_dir, monkeypatch):
    (data_dir / "data.csv").write_text(HEADER + "\n")
    camrcs_cli(monkeypatch, "manifest", "--data", str(data_dir))

    assert (data_dir / "rcs_manifest.json").exists()


def test_status(data_dir, monkeypatch, capsys):
    (data_dir / "data.csv").write_text(
        f"{HEADER}\n"
        "1,nw416,/rdv/project/abc,,,/tmp/,/home/exp1,ngsdata/exp1,1G,,,,,,\n"
        f"2,nw416,/rdv/project/abc,2026-11-02 10:00:00+00:00,,/tmp/,/home/exp2,ngsdata/exp2,1G,,{MD5},,2.5 GB,,0.11.1\n"
        f"3,nw416,/rcs/project/abc,2024-01-05 10:00:00+00:00,2026-11-03 10:00:00+00:00,/tmp/,/home/exp3,ngsdata/exp3,1G,,{MD5},{MD5},2.5 GB,/home/down,0.9.0\n"
        f"4,nw416,/rcs/project/abc,2024-01-05 10:00:00+00:00,,/tmp/,/home/exp4,ngsdata/exp4,1G,,{MD5},,500.0 MB,,0.9.0\n"
    )
    camrcs_cli(monkeypatch, "status", "--data", str(data_dir))
    lines = capsys.readouterr().out.splitlines()

    assert lines[0].split() == [
        "id",
        "status",
        "date",
        "server",
        "size",
        "target_dir",
        "note",
    ]
    assert lines[1].split()[:5] == ["1", "not", "uploaded", "RDV", "/home/exp1"]
    assert lines[1].endswith("camrcs up uploads it")
    assert lines[2].split() == [
        "2",
        "uploaded",
        "2026-11-02",
        "RDV",
        "2.5",
        "GB",
        "/home/exp2",
    ]
    assert lines[3].split() == [
        "3",
        "retrieved",
        "2026-11-03",
        "RCS",
        "2.5",
        "GB",
        "/home/exp3",
    ]
    assert lines[4].endswith("may be stored as a single file")
    assert "4 entries: 1 not uploaded, 2 uploaded, 1 retrieved" in lines
    assert lines[-1].startswith("1 may be stored as a single file")
    assert os.listdir(data_dir) == ["data.csv"]  # no log file


def test_status_without_entries(data_dir, monkeypatch, capsys):
    (data_dir / "data.csv").write_text(HEADER + "\n")
    camrcs_cli(monkeypatch, "status", "--data", str(data_dir))

    assert capsys.readouterr().out == "data.csv has no entries\n"


def test_status_with_invalid_project_dir(data_dir):
    row = {"project_dir": "/home/abc", "date_up": float("nan"), "chunk_size": "1G"}

    assert status.server(row["project_dir"]) == "?"
    assert status.entry_status(row)[0] == status.NOT_UPLOADED


def test_up_and_down_with_special_characters_in_paths(tmp_path, monkeypatch):
    # spaces, quotes, $(...) and glob characters in each path
    name = "exp 1 'x' $(touch pwned) [a]"
    target_dir = tmp_path / "my data $HOME" / name
    target_dir.mkdir(parents=True)
    (target_dir / "data.txt").write_bytes(DATA)
    temp_path = tmp_path / "tmp dir [1]"
    temp_path.mkdir()
    download = tmp_path / "down load $USER" / "exp*"
    download.parent.mkdir()  # rsync only creates the last directory
    remote = tmp_path / "rdv"
    (remote / "ngs data").mkdir(parents=True)
    pd.DataFrame(
        [
            {
                **{column: "" for column in HEADER.split(",")},
                "id": 1,
                "crsid": "nw416",
                "project_dir": "/rdv/project/abc",
                "temp_path": f"{temp_path}/",
                "target_dir": str(target_dir),
                "remote_dest_dir": f"ngs data/{name}",
                "chunk_size": "1K",
                "download_dir": str(download),
            }
        ]
    ).to_csv(tmp_path / "data.csv", index=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(data_csv, "csv_file", str(tmp_path / "data.csv"))
    monkeypatch.setattr("builtins.input", lambda *args: "")

    # transfer to and from a local directory instead of RDV
    for module in [upload, download_module]:
        run = module.run

        def run_locally(command, message=None, run=run):
            command = command.replace(
                "nw416@rdv.uis.cam.ac.uk:/rdv/project/abc", str(remote)
            )
            return run(command, message)

        monkeypatch.setattr(module, "run", run_locally)

    upload.up(False)

    uploaded = remote / "ngs data" / name
    assert len(list(uploaded.glob("*.part-*"))) > 1
    assert (uploaded / f"{name}.tar.gz.manifest.json").exists()
    assert list(temp_path.iterdir()) == [temp_path / f"md5sum_{name}.txt"]

    download_module.down(False, 1)

    assert (download / name / "data.txt").read_bytes() == DATA
    assert rows(tmp_path).loc[1, "md5sum_down"] == rows(tmp_path).loc[1, "md5sum_up"]
    assert not any(path.name == "pwned" for path in tmp_path.rglob("*"))
    assert not (tmp_path / "pwned").exists()


def test_rsync_escape():
    assert download_module.rsync_escape("a[1]*?\\b") == "a\\[1\\]\\*\\?\\\\b"


def test_down_needs_target(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        camrcs_cli(monkeypatch, "down")

    assert (
        "the following arguments are required: -t/--target" in capsys.readouterr().err
    )


def test_down_with_unknown_target(download_dir, caplog):
    with pytest.raises(SystemExit):
        download_module.down(False, 99)

    assert "Entry 99 is not in data.csv" in caplog.text


def test_down_entry_not_uploaded(upload_dir, caplog):
    write_upload_csv(upload_dir.path, ["exp1"])
    with pytest.raises(SystemExit):
        download_module.down(False, 1)

    assert "Entry 1 has not been uploaded yet" in caplog.text


def test_usage_adds_rcs_and_rdv_and_all_units(data_dir, monkeypatch, caplog):
    (data_dir / "data.csv").write_text(
        f"{data_csv.HEADER}\n"
        "1,nw416,/rcs/project/abc,2024,,/tmp/,/home/exp1,ngsdata/exp1,1G,,,,1.5 GB,,0.9.0,\n"
        "2,nw416,/rdv/project/abc,2026,,/tmp/,/home/exp2,ngsdata/exp2,1G,,,,1.0 GB,,0.12.0,1000000000\n"
        "3,nw416,/rdv/project/abc,2026,,/tmp/,/home/exp3,ngsdata/exp3,1G,,,,500.0 KB,,0.12.0,500000\n"
        "4,nw416,/rdv/project/abc,2026,,/tmp/,/home/exp4,ngsdata/exp4,1G,,,,900.0 bytes,,0.12.0,900\n"
        "5,nw416,/rdv/project/abc,2026,,/tmp/,/home/exp5,ngsdata/exp5,1G,,,,,,0.9.0,\n"
        "6,nw416,/rdv/project/abc,,,/tmp/,/home/exp6,ngsdata/exp6,1G,,,,,,,\n"
    )
    caplog.set_level("INFO")
    camrcs_cli(monkeypatch, "usage", "--data", str(data_dir))

    assert "(RCS and RDV): 2.5 GB" in caplog.text
    assert "1 uploaded entries have no archive size" in caplog.text


def test_up_csv_cannot_be_dry_run(data_dir, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        camrcs_cli(monkeypatch, "up", "--csv", "--dry-run", "--data", str(data_dir))

    assert "--csv cannot be used with --dry-run" in capsys.readouterr().err
    assert not (data_dir / "data.csv").exists()


def test_down_space_check_subtracts_parts_already_retrieved(download_dir, monkeypatch):
    parts = sorted(download_dir.remote.glob("exp1.tar.gz.part-*"))
    size = sum(part.stat().st_size for part in parts)
    data_csv.update_csv(1, data_csv.read_csv().loc[1], archive_bytes=str(size))
    # enough for the rest of the retrieval (size), not for all of it (2 * size)
    set_free_space(monkeypatch, 1.5 * size)

    with pytest.raises(SystemExit):
        download_module.down(False, 1)
    assert not download_dir.download.exists()

    download_dir.download.mkdir()
    for part in parts:
        shutil.copy2(part, download_dir.download)
    download_module.down(False, 1)

    assert (download_dir.download / "exp1" / "data.txt").read_bytes() == DATA
