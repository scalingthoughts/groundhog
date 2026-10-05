"""Task packs installed by warren (https://github.com/scalingthoughts/warren).

`warren install <name>` puts a validated task set under
$WARREN_HOME/packs/<name>/<version>/ (default ~/.warren). This module only
reads that layout, so Groundhog needs no dependency on warren itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")


class PackError(Exception):
    pass


@dataclass
class Pack:
    name: str
    version: str
    tasks: Path
    manifest: dict

    @property
    def repo_url(self) -> str:
        return self.manifest["source_repos"][0]["url"]


def warren_home() -> Path:
    return Path(os.environ.get("WARREN_HOME") or Path.home() / ".warren")


def _version_key(v: str) -> tuple:
    m = VERSION_RE.match(v)
    if not m:
        return (-1,)
    major, minor, patch, pre = m.groups()
    pre_key = (1,) if pre is None else (0, *((0, int(p)) if p.isdigit() else (1, p) for p in pre.split(".")))
    return (int(major), int(minor), int(patch), pre_key)


def locate(spec: str, home: Path | None = None) -> Pack:
    """Find an installed pack by "name" (newest version) or "name@version"."""
    name, _, version = spec.partition("@")
    root = (home or warren_home()) / "packs" / name
    hint = f"install it with: warren install {name}" + (f" --version {version}" if version else "")
    if not root.is_dir():
        raise PackError(f"no pack named {name!r} is installed; {hint}")
    if not version:
        versions = [d.name for d in root.iterdir() if (d / "tasks.jsonl").is_file()]
        if not versions:
            raise PackError(f"pack {name!r} has no installed versions; {hint}")
        version = max(versions, key=_version_key)
    where = root / version
    tasks, manifest_path = where / "tasks.jsonl", where / "warren.json"
    if not tasks.is_file() or not manifest_path.is_file():
        raise PackError(f"{name} {version} is not installed; {hint}")
    manifest = json.loads(manifest_path.read_text())
    # warren verified it on install; check again in case the file changed since.
    digest = hashlib.sha256(tasks.read_bytes()).hexdigest()
    if digest != manifest.get("sha256_tasks"):
        raise PackError(f"{tasks} no longer matches its manifest's sha256; reinstall with: warren install {name}")
    if not manifest.get("source_repos"):
        raise PackError(f"{name} {version} names no source repository")
    return Pack(name, version, tasks, manifest)


def add_argument(ap) -> None:
    ap.add_argument("--pack", metavar="NAME[@VERSION]",
                    help="use a task pack installed with `warren install`; the repo defaults to its source")


def resolve_cli(ap, cfg) -> Pack | None:
    """Shared by run, ab and bench: apply --pack, then make cfg.repo a local repository."""
    import argparse
    import sys
    from .repos import repo_arg

    pack = None
    if getattr(cfg, "pack", None):
        if getattr(cfg, "tasks", None) not in (None, ap.get_default("tasks")):
            ap.error("--pack and --tasks are alternatives; pass one")
        try:
            pack = locate(cfg.pack)
        except PackError as exc:
            ap.exit(2, f"error: {exc}\n")
        cfg.tasks = pack.tasks
        cfg.repo = cfg.repo or pack.repo_url
        print(f"pack {pack.name} {pack.version}: {pack.manifest.get('task_count')} tasks "
              f"from {pack.repo_url}", file=sys.stderr)
    if cfg.repo is None:
        ap.error("the repo is required unless --pack names it")
    try:
        cfg.repo = repo_arg(cfg.repo)
    except argparse.ArgumentTypeError as exc:
        ap.error(str(exc))
    return pack
