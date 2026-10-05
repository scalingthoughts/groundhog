"""Task packs: validated task sets that skip mining.

Seven packs ship inside Groundhog (groundhog/data/packs). warren
(https://github.com/scalingthoughts/warren) installs more under
$WARREN_HOME/packs/<name>/<version>/ (default ~/.warren). Both use the same
layout, a warren.json manifest beside tasks.jsonl, and Groundhog only reads
it, so it needs no dependency on warren.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
BUNDLED = Path(__file__).parent / "data" / "packs"


class PackError(Exception):
    pass


@dataclass
class Pack:
    name: str
    version: str
    tasks: Path
    manifest: dict
    bundled: bool = False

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


def roots(home: Path | None = None) -> list[Path]:
    """Where packs live, in order of preference: installed by warren, then bundled."""
    return [(home or warren_home()) / "packs", BUNDLED]


def available(home: Path | None = None) -> dict[tuple[str, str], Path]:
    """(name, version) -> directory, for every pack found; installed wins over bundled."""
    found: dict[tuple[str, str], Path] = {}
    for root in reversed(roots(home)):
        if not root.is_dir():
            continue
        for where in root.glob("*/*"):
            if (where / "tasks.jsonl").is_file() and (where / "warren.json").is_file():
                found[(where.parent.name, where.name)] = where
    return found


def locate(spec: str, home: Path | None = None) -> Pack:
    """Find a pack by "name" (newest version) or "name@version"."""
    name, _, version = spec.partition("@")
    found = available(home)
    versions = [v for (n, v) in found if n == name]
    hint = f"install it with: warren install {name}" + (f" --version {version}" if version else "")
    if not versions:
        bundled = ", ".join(sorted({n for (n, _) in found})) or "none"
        raise PackError(f"no pack named {name!r}; available: {bundled}. Or {hint}")
    if not version:
        version = max(versions, key=_version_key)
    if (name, version) not in found:
        raise PackError(f"{name} {version} is not available (have {', '.join(sorted(versions))}); {hint}")
    where = found[(name, version)]
    tasks = where / "tasks.jsonl"
    manifest = json.loads((where / "warren.json").read_text())
    # warren verified it on install; check again in case the file changed since.
    digest = hashlib.sha256(tasks.read_bytes()).hexdigest()
    if digest != manifest.get("sha256_tasks"):
        raise PackError(f"{tasks} no longer matches its manifest's sha256; reinstall with: warren install {name}")
    if not manifest.get("source_repos"):
        raise PackError(f"{name} {version} names no source repository")
    return Pack(name, version, tasks, manifest, bundled=where.is_relative_to(BUNDLED))


def describe(home: Path | None = None) -> list[tuple[str, str, str, str, str]]:
    """Rows for `groundhog packs`: name, version, tasks, where, description."""
    rows = []
    for (name, version), where in sorted(available(home).items()):
        m = json.loads((where / "warren.json").read_text())
        rows.append((name, version, str(m.get("task_count", "?")),
                     "bundled" if where.is_relative_to(BUNDLED) else "installed", m.get("description", "")))
    return rows


def main() -> int:
    """groundhog packs: list the task packs this machine can run."""
    import argparse
    ap = argparse.ArgumentParser(prog="groundhog packs", description=main.__doc__)
    ap.parse_args()
    rows = describe()
    head = ("NAME", "VERSION", "TASKS", "WHERE")
    widths = [max(len(r[i]) for r in [head, *rows]) for i in range(4)]
    print("  ".join(h.ljust(w) for h, w in zip(head, widths)) + "  DESCRIPTION")
    for r in rows:
        print("  ".join(c.ljust(w) for c, w in zip(r, widths)) + "  " + r[4])
    print("\nrun one:  groundhog ab --pack <name> --agent claude-code --before ... --after ...")
    return 0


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
