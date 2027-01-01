"""Offline pure-Python wheels only. Never invoke setup.py, pip or a wheel entry point."""

import os
import re
import shutil
import sys
import venv

from .projects import COUNT, EXPANDED, checked, digest, extract


def site_path(root):
    return (
        root
        / "env"
        / "lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages"
    )


def install(root, project):
    source = root / "source"
    raw = checked(source / "requirements.txt", project["files"]["requirements.txt"])
    if len(raw) > 32768:
        raise ValueError
    staging = root / "env.new"
    shutil.rmtree(staging, ignore_errors=True)
    site = staging / site_path(root).relative_to(root / "env")
    site.mkdir(parents=True)
    try:
        # Use the venv layout without pip, activation scripts or startup hooks.
        builder = venv.EnvBuilder(symlinks=False, with_pip=False)
        context = builder.ensure_directories(str(staging))
        builder.create_configuration(context)
        builder.setup_python(context)
        for link in staging.iterdir():
            if link.is_symlink():
                link.unlink()
        count = 0
        total = 0
        installed = []
        for line in raw.decode().splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            match = re.fullmatch(r"([A-Za-z0-9][\w.-]*)==([\w.+!-]+)", line, re.ASCII)
            if not match:
                raise ValueError
            name, version = match.groups()
            name = re.sub("[-_.]+", "_", name).lower()
            wheel = f"wheels/{name}-{version}-py3-none-any.whl"
            if wheel not in project["files"]:
                raise ValueError
            data = checked(source / wheel, project["files"][wheel])
            entries, size, _ = extract(data, site)
            total += size
            count += len(entries)
            if (
                count > COUNT
                or total > EXPANDED
                or any(
                    n.endswith((".pth", ".so", ".pyc")) or ".data/" in n
                    for n in entries
                )
            ):
                raise ValueError
            installed.append(line)
        shutil.rmtree(root / "env", ignore_errors=True)
        os.replace(staging, root / "env")
        env = root / "env"
        return installed, {
            f.relative_to(env).as_posix(): digest(f.read_bytes())
            for f in env.rglob("*")
            if f.is_file()
        }
    finally:
        shutil.rmtree(staging, ignore_errors=True)
