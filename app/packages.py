"""Portable, storage-only exports. Only read ZIP containers we just created."""

import hashlib
import json
from io import BytesIO
from zipfile import ZipFile

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .archive import Record, inspect_file, metadata


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    files: list[Record] = Field(min_length=1, max_length=128)


def checked(record, read):
    data = read(record)
    try:
        if inspect_file(record.name, data) != record:
            raise ValueError
    except ValueError:
        raise HTTPException(409, f"Invalid archive entry: {record.name}") from None
    return data


def manifest_entry(record, data):
    return {
        "name": record.name,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        **metadata(data),
    }


def verify(buffer, expected):
    with ZipFile(buffer) as package:
        if package.namelist() != [
            "manifest.json",
            *["files/" + f.name for f in expected],
        ]:
            raise ValueError("Unexpected package members")
        entries = []
        for f in expected:
            data = package.read("files/" + f.name)
            if inspect_file(f.name, data) != f:
                raise ValueError("Invalid member")
            entries.append(manifest_entry(f, data))
        if json.loads(package.read("manifest.json")) != {
            "version": 1,
            "files": entries,
        }:
            raise ValueError("Invalid manifest")


def build(selected, records, read):
    available = {f.name: f for f in records}
    if len({f.name.casefold() for f in selected}) != len(selected):
        raise HTTPException(409, "Duplicate export names")
    if any(available.get(f.name) != f for f in selected):
        raise HTTPException(409, "Archive changed. Refresh your selection.")
    contents = [checked(f, read) for f in selected]
    entries = [
        manifest_entry(f, data) for f, data in zip(selected, contents, strict=True)
    ]
    buffer = BytesIO()
    with ZipFile(buffer, "w") as package:
        package.writestr(
            "manifest.json", json.dumps({"version": 1, "files": entries}, indent=2)
        )
        for f, data in zip(selected, contents, strict=True):
            package.writestr("files/" + f.name, data)
    verify(buffer, selected)
    return buffer.getvalue()
