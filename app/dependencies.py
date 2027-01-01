"""Offline pure-Python wheels only. Never invoke setup.py, pip or a wheel entry point."""

import os
import re
import shutil
import sys
import sysconfig

from .projects import EXPANDED, checked, extract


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
        # A minimal venv, no pip, shell wrappers, links or site startup hooks.
        (staging / "bin").mkdir()
        shutil.copyfile(sys.executable, staging / "bin/python")
        (staging / "bin/python").chmod(0o500)
        (staging / "pyvenv.cfg").write_text(
            f"home = {sysconfig.get_config_var('BINDIR')}\ninclude-system-site-packages = false\nversion = {sysconfig.get_python_version()}\n"
        )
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
            if total > EXPANDED or any(
                n.endswith((".pth", ".so", ".pyc")) or ".data/" in n for n in entries
            ):
                raise ValueError
            installed.append(line)
        shutil.rmtree(root / "env", ignore_errors=True)
        os.replace(staging, root / "env")
        return installed
    finally:
        shutil.rmtree(staging, ignore_errors=True)
