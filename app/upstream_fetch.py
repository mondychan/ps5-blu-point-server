"""Fetch upstream ps5-blu-point source from GitHub.

Downloads the repository tarball at the pinned commit into a local directory
so that ``exploit.py`` and all its imports (poc.py, offsets.py, rop.py,
chains/, external/) are available on disk.

A manifest file records the SHA-256 of every extracted file so that
``ensure()`` can detect tampering on subsequent calls.
"""

import hashlib
import io
import os
import shutil
import tarfile

import httpx

REPO = "Gl0ttis/ps5-blu-point"
ARCHIVE_URL = "https://github.com/{repo}/archive/{commit}.tar.gz"
MANIFEST = ".blu-point-manifest"


def _tree_hash(root):
    """SHA-256 of every file under *root*, sorted by relative path."""
    entries = []
    for dirpath, dirnames, filenames in os.walk(root):
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if rel == MANIFEST:
                continue
            with open(full, "rb") as f:
                entries.append(rel + "\0" + hashlib.sha256(f.read()).hexdigest())
    entries.sort()
    return hashlib.sha256("\n".join(entries).encode()).hexdigest()


def _write_manifest(root):
    """Write a manifest file recording the tree hash."""
    path = os.path.join(root, MANIFEST)
    with open(path, "w") as f:
        f.write(_tree_hash(root))


def _verify_manifest(root):
    """Return True if the manifest matches the current tree."""
    path = os.path.join(root, MANIFEST)
    if not os.path.isfile(path):
        return False
    with open(path) as f:
        stored = f.read().strip()
    return stored == _tree_hash(root)


def fetch(commit, dest):
    """Download and extract the upstream tarball into *dest*.

    Returns the path to the extracted source root (e.g. ``dest/<sha12>/``).
    """
    url = ARCHIVE_URL.format(repo=REPO, commit=commit)
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        data = response.content

    if len(data) > 64 * 1024 * 1024:
        raise ValueError("Upstream archive too large")

    # Extract into a temporary directory, then rename atomically.
    staging = dest / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            members = archive.getmembers()
            if len(members) > 2048:
                raise ValueError("Too many archive entries")
            total = sum(m.size for m in members)
            if total > 64 * 1024 * 1024:
                raise ValueError("Expanded archive too large")
            for member in members:
                if member.issym() or member.islnk():
                    raise ValueError("Symlinks not allowed")
                if not member.isfile() and not member.isdir():
                    raise ValueError("Unexpected entry type")
                name = member.name
                if ".." in name.split("/"):
                    raise ValueError("Path traversal in archive")
            archive.extractall(staging, filter="data")

        # The tarball root is a single directory like "ps5-blu-point-<sha>/".
        entries = list(staging.iterdir())
        if len(entries) != 1 or not entries[0].is_dir():
            raise ValueError("Unexpected archive layout")
        source = entries[0]

        # Validate that exploit.py exists.
        if not (source / "exploit.py").is_file():
            raise ValueError("exploit.py not found in archive")

        # Write integrity manifest before moving into place.
        _write_manifest(str(source))

        # Move to final location.
        final = dest / commit[:12]
        if final.exists():
            shutil.rmtree(final)
        os.replace(source, final)
        return final
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def ensure(commit, dest):
    """Return the source root, fetching if not already present or tampered."""
    target = dest / commit[:12]
    if target.is_dir() and (target / "exploit.py").is_file():
        if _verify_manifest(str(target)):
            return target
    return fetch(commit, dest)