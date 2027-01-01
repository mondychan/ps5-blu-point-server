"""Observe public metadata only. Never fetch upstream files."""

import re

import httpx

REPO = "Gl0ttis/ps5-blu-point"
BASE = "https://api.github.com/repos/" + REPO


def latest(token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with httpx.Client(headers=headers, timeout=12) as client:
        sha = client.get(BASE + "/commits/HEAD").raise_for_status().json()["sha"]
        response = client.get(BASE + "/releases/latest")
        tag = (
            None
            if response.status_code == 404
            else response.raise_for_status().json()["tag_name"]
        )
    if not re.fullmatch("[a-f0-9]{40}", sha) or (
        tag is not None and not re.fullmatch(r"[A-Za-z0-9._+/-]{1,100}", tag)
    ):
        raise ValueError("Unexpected GitHub metadata")
    return {"commit": sha, "release": tag}
