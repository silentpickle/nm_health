# Copyright (c) 2026 nm_health contributors
"""Backing up downloads to the bucket: nothing is replaced, nothing damaged goes in or comes out."""

import base64
import hashlib
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any, cast

import pytest

from nm_health.agencies import backup, collect
from nm_health.agencies.backup import BackupError, Bucket

SECRETS = {backup.ACCOUNT: "account", backup.KEY_ID: "id", backup.KEY: "key"}
FETCHED = "2026-12-23T18:24:03+00:00"
SAVED_AS = "agencies/chicago/2026-12-23T182403Z.tar"


class FakeR2:
    """The few calls we make, kept in memory: a page holds one file, so reading only the first page shows."""

    def __init__(self) -> None:
        """Start with nothing kept."""
        self.files: dict[str, bytes] = {}

    def get_paginator(self, _operation: str) -> "FakeR2":
        """Pages come from here too."""
        return self

    def paginate(self, *, Bucket: str, Prefix: str) -> Iterator[dict[str, Any]]:  # noqa: N803 - boto3's names
        """An empty page, then a page for each file under the prefix."""
        assert Bucket == "bucket"
        yield {}
        yield from ({"Contents": [{"Key": key}]} for key in self.files if key.startswith(Prefix))

    def put_object(self, *, Key: str, Body: IO[bytes], ContentMD5: str, IfNoneMatch: str, **_rest: str) -> None:  # noqa: N803
        """Keep the file, if every safeguard was sent."""
        body = Body.read()
        assert IfNoneMatch == "*"
        assert ContentMD5 == base64.b64encode(hashlib.md5(body, usedforsecurity=False).digest()).decode()
        assert Key not in self.files
        self.files[Key] = body

    def download_fileobj(self, _bucket: str, key: str, into: IO[bytes]) -> None:
        """Write the file out."""
        into.write(self.files[key])


@pytest.fixture
def r2() -> FakeR2:
    """An empty bucket."""
    return FakeR2()


@pytest.fixture
def bucket(r2: FakeR2) -> Bucket:
    """The connection to it."""
    return Bucket("bucket", cast("Any", r2))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A finished download of two files."""
    return _download(tmp_path / "chicago", b"rows", FETCHED)


def _download(folder: Path, body: bytes, fetched: str) -> Path:
    saver = collect.start(folder, "test", 1, 0)
    saver.keep(body, "inspections.json", "https://example.test")
    saver.keep(b"more", "places.json", "https://example.test")
    collect.finish(saver, folder)
    manifest = folder / collect.MANIFEST
    manifest.write_text(manifest.read_text().replace(collect.fetched_at(folder), fetched))
    return folder


def _contents(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def test_backup_comes_back_the_same(bucket: Bucket, r2: FakeR2, folder: Path) -> None:
    """What was saved is what a restore writes, and nothing is left beside it."""
    before = _contents(folder)
    assert "backed up" in backup.backup(bucket, folder)
    assert list(r2.files) == [SAVED_AS]
    shutil.rmtree(folder)
    assert backup.restore(bucket, folder) == f"chicago: restored {SAVED_AS}"
    assert _contents(folder) == before
    assert list(folder.parent.iterdir()) == [folder]


def test_second_backup_sends_nothing(bucket: Bucket, folder: Path) -> None:
    """The same download is never sent twice (the fake refuses a name it holds)."""
    backup.backup(bucket, folder)
    assert backup.backup(bucket, folder) == "chicago: already backed up"


def test_later_download_kept_beside_and_restored(bucket: Bucket, r2: FakeR2, folder: Path) -> None:
    """A later download gets its own file, and a restore takes the newest."""
    backup.backup(bucket, folder)
    newer = _contents(_download(folder, b"newer", "2026-12-24T01:00:00+00:00"))
    backup.backup(bucket, folder)
    assert len(r2.files) == len({b"rows", b"newer"})
    shutil.rmtree(folder)
    backup.restore(bucket, folder)
    assert _contents(folder) == newer


def test_damaged_file_not_backed_up(bucket: Bucket, r2: FakeR2, folder: Path) -> None:
    """A file that changed since its download would be locked in for good."""
    shutil.copy(folder / "places.json.gz", folder / "inspections.json.gz")
    with pytest.raises(BackupError, match=r"inspections\.json\.gz is not as it was downloaded"):
        backup.backup(bucket, folder)
    assert not r2.files


def test_unfinished_download_refused(bucket: Bucket, tmp_path: Path) -> None:
    """A folder with no manifest isn't a whole download."""
    (tmp_path / "austin").mkdir()
    with pytest.raises(BackupError, match="no finished download"):
        backup.backup(bucket, tmp_path / "austin")


def test_restore_never_replaces(bucket: Bucket, folder: Path) -> None:
    """A download on this computer is never written over."""
    backup.backup(bucket, folder)
    with pytest.raises(BackupError, match="already there"):
        backup.restore(bucket, folder)


def test_restore_without_backup_stops(bucket: Bucket, folder: Path) -> None:
    """Another agency whose name starts the same doesn't count."""
    backup.backup(bucket, folder)
    with pytest.raises(BackupError, match="no backup"):
        backup.restore(bucket, folder.with_name("chic"))


def test_missing_secret_named() -> None:
    """The message says which name is missing, never a value."""
    with pytest.raises(BackupError, match=r"not set: R2_ACCESS_KEY_ID\."):
        backup.connect("bucket", SECRETS | {backup.KEY_ID: ""})


def test_connects_to_own_account() -> None:
    """The address comes from the account's number."""
    assert backup.connect("bucket", SECRETS).client.meta.endpoint_url == "https://account.r2.cloudflarestorage.com"
