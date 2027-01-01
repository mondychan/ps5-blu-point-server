"""Generate an auditable metadata-only change for review."""

import json
import os
from pathlib import Path

import httpx

from app.upstream import BASE, REPO, latest


def sync(root, token):
    pin = root / "upstream.json"
    old = json.loads(pin.read_text())
    new = latest(token)
    if old == new:
        return
    compare = f"{old['commit']}...{new['commit']}"
    summary = [
        f"Stable release comparison from `{old['release']}` to `{new['release']}`.",
        f"[Compare commits](https://github.com/{REPO}/compare/{compare})",
        "This change updates reference metadata only.",
    ]
    if old["commit"] != new["commit"]:
        response = httpx.get(
            BASE + "/compare/" + compare,
            params={"per_page": 1},
            headers={"Authorization": "Bearer " + token},
            timeout=15,
        )
        if response.is_success:
            data = response.json()
            paths = [entry["filename"].lower() for entry in data.get("files", [])]
            categories = {
                "Documentation": (".md", ".rst", "docs/"),
                "Dependencies": (
                    "requirements",
                    "lock",
                    "package.json",
                    "dockerfile",
                    "pyproject",
                ),
                "Interfaces": ("api", "interface", "schema", "protocol"),
            }
            summary.append(
                "Changed paths by category (first 300 files, heuristic) — "
                + ", ".join(
                    f"{label} {sum(any(token in name for token in tokens) for name in paths)}"
                    for label, tokens in categories.items()
                )
            )
            summary.append(
                f"GitHub reports {int(data['ahead_by'])} commits ahead and {int(data['behind_by'])} behind the pin."
            )
        else:
            summary.append("Comparison unavailable. Inspect history before merging.")
    version = root / "VERSION"
    major, minor, patch = map(int, version.read_text().strip().split("."))
    previous = f"{major}.{minor}.{patch}"
    proposed = f"{major}.{minor}.{patch + 1}"
    metadata = root / "blu_point/config.yaml"
    metadata.write_text(
        metadata.read_text().replace(f'version: "{previous}"', f'version: "{proposed}"')
    )
    version.write_text(proposed + "\n")
    for filename in (".env.example", "compose.yaml"):
        path = root / filename
        prefix = "ps5-blu-point-server:"
        path.write_text(path.read_text().replace(prefix + previous, prefix + proposed))
    (root / "upstream.previous.json").write_text(pin.read_text())
    pin.write_text(json.dumps(new, indent=2) + "\n")
    (root / "summary.md").write_text("\n\n".join(summary) + "\n")


if __name__ == "__main__":
    sync(Path.cwd(), os.environ["GH_TOKEN"])
