=============
User guide
=============

RCS and RDV
-------------

``camrcs`` works with both Research Cold Storage (RCS) and its replacement, `Research DataVault (RDV) <https://docs.hpc.cam.ac.uk/storage/rdv/index.html>`_. The login address is selected for each entry from `project_dir` in *data.csv*:

.. csv-table::
   :header: "project_dir starts with", "Login address"

   "``/rdv/``", "``rdv.uis.cam.ac.uk``"
   "``/rcs/``", "``rcs.uis.cam.ac.uk``"

``camrcs`` stops with an error if `project_dir` starts with anything else.

.. warning:: RCS is now read-only, so new uploads should go to RDV. Once data has moved to RDV, update `project_dir` of the entries in *data.csv*.


All options
-------------

``camrcs init``: create an empty *data.csv* (see `Create data.csv file`_).

``camrcs up``: upload all entries in *data.csv* without a value for `date_up`.

.. csv-table::
   :header: "Option", "Description"
   :widths: 20, 80

   "``-k``, ``--keep``", "Keep split archive files of target dir"
   "``-c``, ``--csv``", "Create an empty *data.csv* (deprecated: use ``camrcs init``)"
   "``--no-space-check``", "Do not check for free disk space in `temp_path` before creating an archive"
   "``-n``, ``--dry-run``", "Run the checks and print the commands without running them (see `Dry run`_)"

``camrcs down``: retrieve one archive.

.. csv-table::
   :header: "Option", "Description"
   :widths: 20, 80

   "``-t``, ``--target``", "Target archive (``id`` in *data.csv*) to retrieve (required)"
   "``-k``, ``--keep``", "Keep the retrieved compressed archive (*.tar.gz*) after unpacking"
   "``--no-space-check``", "Do not check for free disk space in `download_dir` before retrieving"
   "``-n``, ``--dry-run``", "Run the checks and print the commands without running them (see `Dry run`_)"

``camrcs usage``: print the estimated size of all uploaded archives, on RCS and RDV together. This is calculated from *data.csv*, without connecting to the server.

``camrcs status``: list the entries in *data.csv*: not uploaded, uploaded or retrieved. See `Status`_.

``camrcs manifest``: write *rcs_manifest.json* with all entries uploaded to RCS. See `Manifests`_.

``camrcs version``: print version and quit.

``init``, ``up``, ``down``, ``usage``, ``status`` and ``manifest`` use *data.csv* in the current directory. To use another one, give its path, or the directory containing it, with ``-d PATH`` or ``--data PATH``:

.. code-block:: console

    $ camrcs up --data path/to/data.csv
    $ camrcs down --data path/to/storefile -t 1

Each run of ``up``, ``down`` and ``usage`` writes a log file to a *logs* folder in the directory containing *data.csv*. ``manifest`` writes *rcs_manifest.json* to the directory containing *data.csv*.


Create data.csv file
-----------------------

``camrcs`` requires a *data.csv* file that contains the information for all directories that need to be archived:

.. csv-table:: data.csv
   :file: data_pre.csv
   :header-rows: 1


An empty *data.csv* file can be generated before first use:

.. code-block:: console

    $ cd path/to/storefile
    $ camrcs init

or, from any directory:

.. code-block:: console

    $ camrcs init --data path/to/storefile

``camrcs init`` does not overwrite an existing *data.csv*. ``camrcs up --csv`` does the same, but is deprecated.

`date_up`, `date_down`, `md5sum_up`, `md5sum_down`, `archive_size`, `version` and `archive_bytes` are filled in by ``camrcs``. `archive_size` is the size of the archive rounded to one decimal (e.g. 78.1 GB); `archive_bytes` is the exact size in bytes, recorded since version 0.12.0. For older entries, ``camrcs`` uses `archive_size` instead. `download_dir` is only used by ``camrcs down``, so it can be added when an archive is retrieved.

Paths may contain spaces and other special characters: ``camrcs`` quotes them in each command it runs.

.. warning:: Check `remote_dest_dir` before uploading. Files may not be renamed or moved on the server afterwards.


Creating remote destination directory
-----------------------------------------------

``rsync`` only creates the last directory of `remote_dest_dir`. If higher levels of this path do not yet exist, the user has to create them manually using ``sftp``, connecting to the login address for `project_dir`.

For example, to store data in the new path `data/exp1` run:

.. code-block:: console

    $ sftp <crsid>@rdv.uis.cam.ac.uk
    Password:
    Connected to rdv.uis.cam.ac.uk.
    sftp> cd <project_dir>
    sftp> mkdir data
    sftp> mkdir data/exp1
    sftp> quit


.. note:: If `remote_dest_dir` is a path with only one level or when only the lowest level does not yet exist, then this step can be skipped.

Archive data
----------------------

To archive data:

.. code-block:: console

    $ cd path/to/data.csv
    $ camrcs up

``camrcs`` will then proceed to archive all directories specified in *data.csv* that have not been uploaded yet.

The workflow consists of the following steps for each directory:

    1. Check for free disk space in `temp_path`
        * The compressed archive can be up to about the size of the target directory, so this much space must be free. Otherwise the directory is skipped. Use ``--no-space-check`` if the data compresses well enough to fit.
    2. Creation of compressed tar file of target directory
    3. Generation of md5sum of tar file
        * This can be used to check data integrity when retrieving the archive
    4. Splitting of tar file into multiple parts
        * The split file size can be set in *data.csv* under the *chunk_size* header
    5. Generation of the manifest, for RDV only (see `Manifests`_)
    6. Pressing Enter to start the upload, followed by logging in
        * The upload starts on request, as ``rsync`` can time out if the login is not completed promptly
    7. Uploading of split tar file, and for RDV also the manifest
    8. Removal of the local split tar files in `temp_path`, and the files ``camrcs`` keeps alongside them (such as the manifest), unless ``--keep`` is used


Dry run
-------------------------

To check new entries in *data.csv* before archiving or retrieving them:

.. code-block:: console

    $ camrcs up --dry-run
    $ camrcs down -t 1 --dry-run

``camrcs`` then runs its checks (`project_dir`, `target_dir`, `chunk_size` and free disk space) and prints each command it would run, without running it. It does not ask to press Enter, and does not log in, create, upload, retrieve or remove anything, apart from writing its log file (see `All options`_). *data.csv* is not changed. ``camrcs up --csv`` cannot be combined with ``--dry-run``. For entries that may be affected by the single-part upload bug, ``camrcs down --dry-run`` does not check whether `remote_dest_dir` is a file, as this needs a login, so it prints the command for a directory.


Status
-------------

To see the status of each entry in *data.csv*:

.. code-block:: console

    $ camrcs status

    id  status        date        server  size      target_dir         note
    1   uploaded      2026-11-02  RDV     91.0 GB   /data/exp1
    2   uploaded      2025-06-02  RCS     843.8 MB  /data/exp2         may be stored as a single file
    3   retrieved     2026-11-30  RCS     55.3 GB   /data/exp3
    4   not uploaded              RDV               /data/exp4         camrcs up uploads it

    4 entries: 1 not uploaded, 2 uploaded, 1 retrieved
    1 may be stored as a single file (single-part upload bug): check these on the server

`date` is the date of the upload, or of the retrieval for retrieved entries. Entries that may be stored as a single file are those that could be affected by the single-part upload bug (see `Retrieve data`_). This is calculated from *data.csv*, without connecting to the server, and no log file is written.


Manifests
-------------------------

Each upload to RDV includes a file named *<target directory>.tar.gz.manifest.json* alongside the split tar files. It describes the archive without needing *data.csv*: the entry in *data.csv*, its paths, the ``camrcs`` version, the md5sum of the archive, and the size and md5sum of each part. Generating the md5sum of each part adds some time before ``camrcs`` asks to press Enter. If ``camrcs`` is cancelled, it continues from the last finished part when run again, as the md5sums are saved in *<target directory>.tar.gz.part_md5sums.json* in `temp_path` until the upload is finished.

Files already on RCS have no manifest, as RCS is read-only. To record these entries in one file:

.. code-block:: console

    $ cd path/to/data.csv
    $ camrcs manifest

This writes *rcs_manifest.json* from *data.csv*, without connecting to the server. `may_be_stored_as_file` is true for entries that could be affected by the single-part upload bug (see `Retrieve data`_). The sizes in *data.csv* can only show that this is possible, so check these entries on the server.

Keep *data.csv* safe too. ``camrcs`` keeps the previous version as *data.csv.bak* each time it updates the file.

Other entries in *data.csv* can be edited during a transfer. If the entry being transferred is deleted, or its `project_dir`, `target_dir` or `remote_dest_dir` changes, ``camrcs`` does not update it. The values that could not be recorded are logged instead, and after an upload the local archive files of that entry are kept.


Retrieve data
-------------------------

To retrieve data:

.. code-block:: console

    $ cd path/to/data.csv
    $ camrcs down -t 1

The value of the ``-t`` flag should correspond to the ``id`` header in *data.csv*. The entry must have been uploaded, and `download_dir` must be set for it.

.. note::
   Before version 0.10.0, an archive consisting of a single part could be stored as a file named `remote_dest_dir`, if that directory did not yet exist. ``camrcs down`` detects this for entries in *data.csv* uploaded with these versions, which requires one extra login.

The workflow consists of the following steps:

    1. Check for free disk space in `download_dir`
        * At least twice `archive_size` must be free (three times with ``--keep``): the split files, the unpacked tar file and the extracted files each take about the archive size or more. Parts already retrieved by an earlier run are subtracted from this. If the size of the archive is not in *data.csv*, this check is skipped.
    2. Retrieval of split archive files, and for RDV also the manifest
    3. Comparison of the size and md5sum of each split file with the manifest, for RDV only
    4. Concatenation of split archive files into one archive file, removing each split file along the way
    5. Generation of md5sum of assembled tar file
    6. Comparison of md5sums (uploaded data vs retrieved data)
    7. Extraction of compressed archive file to destination directory
    8. Removal of compressed archive file, unless ``--keep`` is used

If a split file is missing or incorrect in step 3, ``camrcs down`` removes the incorrect split files and stops before anything is concatenated. Run it again to retrieve them. Uploads to RCS, and uploads before version 0.11.0, have no manifest, so their split files can only be checked together in step 6. If that comparison fails, run ``camrcs down`` again: it replaces the incorrect archive.
