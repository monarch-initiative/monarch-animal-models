#!/usr/bin/env python3
"""Regenerate `config/pending_dismech_prs.json`: the `model_mappings` open DisMech PRs add.

Why this file exists
--------------------
A worklist built only from DisMech `main` offers records that a reviewed,
unmerged pull request already maps, so two people curate the same model. The
build cannot ask GitHub -- it is offline and has no token -- so the pull
requests' links are refreshed into a committed config by this script, and the
build reads it to mark those rows `PENDING_PR`.

It is a cache of *other people's open work*, not a source of truth: a link here
is DisMech's to merge, and once it merges the same link arrives through
`main` and the row flips to `CONFIRMED` on the next build. Running this again
after a merge simply drops it.

    python scripts/refresh_pending_dismech_prs.py --dismech-root ../dismech

Needs a DisMech checkout whose `origin` has the pull requests' branches
fetched, and `gh` authenticated for the open-PR list. It never writes to the
DisMech checkout.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPOSITORY = "monarch-initiative/dismech"
OUTPUT = Path(__file__).resolve().parents[1] / "config/pending_dismech_prs.json"


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    )
    return result.stdout


def _open_pull_requests() -> list[dict]:
    out = subprocess.run(
        [
            "gh", "pr", "list", "--repo", REPOSITORY, "--state", "open", "--limit", "500",
            "--json", "number,headRefName,title,url",
        ],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


def _mappings_in_file(root: Path, ref: str, path: str) -> list[dict]:
    """Every `model_mappings` link one entry file carries at one revision."""
    import yaml

    try:
        text = _git(root, "show", f"{ref}:{path}")
    except subprocess.CalledProcessError:
        return []
    if "model_mappings:" not in text:
        return []
    data = yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    if not isinstance(data, dict):
        return []
    found: list[dict] = []
    for model in data.get("animal_models") or []:
        if not isinstance(model, dict):
            continue
        for mapping in model.get("model_mappings") or []:
            term = (mapping or {}).get("term") or {}
            if not term.get("id"):
                continue
            found.append(
                {
                    "dismech_entry": f"disorder:{Path(path).stem}",
                    "dismech_file": path,
                    "model_name": model.get("name"),
                    "model_genotype": model.get("genotype"),
                    "record_id": term["id"],
                    "record_label": term.get("label"),
                    "mapping_predicate": mapping.get("mapping_predicate"),
                }
            )
    return found


def _mappings_in_branch(root: Path, branch: str) -> list[dict]:
    """Only the links a branch *adds*: a file it merely edits may already carry some."""
    diff = _git(root, "diff", "--name-only", f"origin/main...{branch}", "--", "kb")
    files = [f for f in diff.splitlines() if f.endswith(".yaml") and ".history." not in f]
    found: list[dict] = []
    for path in files:
        on_main = {
            (item["dismech_entry"], item["record_id"])
            for item in _mappings_in_file(root, "origin/main", path)
        }
        found.extend(
            item
            for item in _mappings_in_file(root, branch, path)
            if (item["dismech_entry"], item["record_id"]) not in on_main
        )
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dismech-root",
        type=Path,
        default=Path(os.environ.get("DISMECH_ROOT", "../dismech")),
        help="a DisMech checkout whose origin has the pull requests' branches",
    )
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    root = args.dismech_root.expanduser().resolve()

    pulls = _open_pull_requests()
    mappings: list[dict] = []
    covered: list[dict] = []
    branches = set(
        line.strip().removeprefix("origin/")
        for line in _git(root, "branch", "-r", "--format=%(refname:short)").splitlines()
    )
    for pull in sorted(pulls, key=lambda p: p["number"]):
        branch = pull["headRefName"]
        if branch not in branches:
            continue
        found = _mappings_in_branch(root, f"origin/{branch}")
        if not found:
            continue
        for item in found:
            mappings.append({**item, "pull_request": pull["number"]})
        covered.append(
            {
                "number": pull["number"],
                "branch": branch,
                "title": pull["title"],
                "url": pull["url"],
                "mapping_count": len(found),
            }
        )
    document = {
        "schema_version": 1,
        "repository": f"https://github.com/{REPOSITORY}",
        "note": (
            "Links that open DisMech pull requests add to animal_models[].model_mappings. "
            "Generated by scripts/refresh_pending_dismech_prs.py; refresh it when the open "
            "pull requests change. A link here is not merged and is not evidence."
        ),
        "dismech_main_revision": _git(root, "rev-parse", "origin/main").strip(),
        "pull_requests": covered,
        "mappings": sorted(
            mappings, key=lambda item: (item["pull_request"], item["dismech_entry"], item["record_id"])
        ),
    }
    args.output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(
        f"{len(mappings)} pending mapping(s) from {len(covered)} open pull request(s) "
        f"-> {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
