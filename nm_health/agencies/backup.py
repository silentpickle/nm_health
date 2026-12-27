# Copyright (c) 2026 nm_health contributors
"""Keep each agency's download in this project's own R2 bucket, and bring one back.

Why: docs/DESIGN.md#downloads-are-backed-up-outside-git
"""

import base64
import gzip
import hashlib
import json
import os
import tarfile
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config

from nm_health.agencies.collect import MANIFEST, fetched_at

if TYPE_CHECKING:
    from types_boto3_s3 import S3Client

ACCOUNT, KEY_ID, KEY = "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"  # from secrets.env
CHUNK = 1 << 20
RESTORING_SUFFIX = ".restoring"


class BackupError(Exception):
    """A download can't be backed up or brought back; nothing already saved is changed."""


@dataclass(frozen=True)
class Bucket:
    """The bucket, and the connection to it."""

    name: str
    client: "S3Client"


def connect(name: str, environment: Mapping[str, str] = os.environ) -> Bucket:
    """Open the bucket with the key in secrets.env."""
    missing = [secret for secret in (ACCOUNT, KEY_ID, KEY) if not environment.get(secret)]
    if missing:
        msg = f"not set: {', '.join(missing)}. Put them in secrets.env and run with: uv run --env-file secrets.env"
        raise BackupError(msg)
    client = boto3.client(
        "s3",
        endpoint_url=f"https://{environment[ACCOUNT]}.r2.cloudflarestorage.com",
        aws_access_key_id=environment[KEY_ID],
        aws_secret_access_key=environment[KEY],
        region_name="auto",
        # R2 checks the MD5 we send; boto3's own newer checksums are Amazon's.
        config=Config(request_checksum_calculation="when_required", response_checksum_validation="when_required"),
    )
    return Bucket(name, client)


def _prefix(folder: Path) -> str:
    return f"agencies/{folder.name}/"


def _key(folder: Path) -> str:
    """'agencies/chicago/2026-12-23T182403Z.tar': one per download, so a later one never needs its name."""
    fetched = fetched_at(folder)
    if not fetched:
        msg = f"{folder.name}: no finished download to back up"
        raise BackupError(msg)
    return f"{_prefix(folder)}{fetched.removesuffix('+00:00').replace(':', '')}Z.tar"


def _expect_whole(folder: Path) -> None:
    """Stop when a file isn't what was downloaded: a locked backup of a damaged file would stay damaged."""
    files = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))["files"]
    for name, sha256 in {file["file"]: file["sha256"] for file in files}.items():
        if hashlib.sha256(gzip.decompress((folder / name).read_bytes())).hexdigest() != sha256:
            msg = f"{folder.name}: {name} is not as it was downloaded"
            raise BackupError(msg)


def _saved(bucket: Bucket, prefix: str) -> list[str]:
    """What the bucket holds under a prefix, oldest first."""
    pages = bucket.client.get_paginator("list_objects_v2").paginate(Bucket=bucket.name, Prefix=prefix)
    return sorted(found["Key"] for page in pages for found in page.get("Contents", []))


def backup(bucket: Bucket, folder: Path) -> str:
    """Copy the agency's last download to the bucket, unless it is there; returns what to say about it."""
    key = _key(folder)
    if key in _saved(bucket, _prefix(folder)):
        return f"{folder.name}: already backed up"
    _expect_whole(folder)
    with tempfile.TemporaryFile() as packed:
        with tarfile.open(fileobj=packed, mode="w") as tar:
            tar.add(folder, arcname=folder.name)
        size = packed.tell()
        packed.seek(0)
        md5 = hashlib.file_digest(packed, lambda: hashlib.md5(usedforsecurity=False)).digest()
        packed.seek(0)
        bucket.client.put_object(
            Bucket=bucket.name,
            Key=key,
            Body=packed,
            ContentMD5=base64.b64encode(md5).decode(),
            IfNoneMatch="*",  # never over another file
        )
    return f"{folder.name}: backed up {size / CHUNK:,.1f} MB as {key}"


def restore(bucket: Bucket, folder: Path) -> str:
    """Bring the agency's newest backup back to its folder, which must not be there; returns what to say about it."""
    if folder.exists():
        msg = f"{folder.name}: {folder} is already there; move it away first"
        raise BackupError(msg)
    saved = _saved(bucket, _prefix(folder))
    if not saved:
        msg = f"{folder.name}: no backup in {bucket.name}"
        raise BackupError(msg)
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, suffix=RESTORING_SUFFIX) as unpacked:
        with tempfile.TemporaryFile() as packed:
            bucket.client.download_fileobj(bucket.name, saved[-1], packed)
            packed.seek(0)
            with tarfile.open(fileobj=packed) as tar:
                tar.extractall(unpacked, filter="data")
        whole = Path(unpacked) / folder.name
        _expect_whole(whole)
        whole.rename(folder)
    return f"{folder.name}: restored {saved[-1]}"
