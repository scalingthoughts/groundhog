"""Instruction and config files under test, laid over each task's workspace (#79).

The change people most often make to a coding agent is not a flag. It is an
edit to CLAUDE.md, AGENTS.md, .claude/ settings or a rules file. `groundhog ab
--files CLAUDE.md,.claude --before-files main --after-files my-branch` runs the
same agent command on both sides and differs only in those files.

Each side's files are resolved once, from a git ref or a directory, and written
to an overlay directory. `run --overlay DIR` lays them over every workspace
before the agent starts:

- "replace" (the default): every listed path is removed first, so a task whose
  historical parent has its own CLAUDE.md gets the side's version or none. The
  two sides then differ only in the files under test.
- "merge": the parent's files stay unless the side provides a replacement.

Overlaid paths are Groundhog's setup, like the task's tests: they are committed
with the tests when tests are committed, and left out of the agent's diff and
changed files, so they are never graded as the agent's edits.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

POLICIES = ("replace", "merge")


class OverlayError(ValueError):
    pass


@dataclass
class Overlay:
    paths: list[str]                                # the paths under test, as given
    files: dict[str, bytes] = field(default_factory=dict)  # this side's content
    policy: str = "replace"
    source: str = ""                                # ref or directory, for the record

    @property
    def hash(self) -> str:
        """Identity of what this side hands the agent; two sides with the same hash are the same setup."""
        h = hashlib.sha256()
        h.update(json.dumps({"paths": sorted(self.paths), "policy": self.policy}).encode())
        for rel in sorted(self.files):
            h.update(rel.encode() + b"\0" + hashlib.sha256(self.files[rel]).digest())
        return h.hexdigest()[:16]

    def covers(self, rel: str) -> bool:
        """Whether a repository path is one of the paths under test, or inside one."""
        rel = rel.strip("/")
        return any(rel == p or rel.startswith(p + "/") for p in self.paths)

    def apply(self, tree: Path) -> None:
        """Lay this side's files over a workspace."""
        if self.policy == "replace":
            for rel in self.paths:
                target = tree / rel
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                elif target.exists() or target.is_symlink():
                    target.unlink()
        for rel, data in self.files.items():
            target = tree / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            target.write_bytes(data)

    def write(self, directory: Path) -> None:
        if directory.exists():
            shutil.rmtree(directory)
        (directory / "files").mkdir(parents=True)
        for rel, data in self.files.items():
            target = directory / "files" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (directory / "overlay.json").write_text(json.dumps(
            {"paths": self.paths, "policy": self.policy, "source": self.source,
             "files": sorted(self.files), "hash": self.hash}, indent=2) + "\n")

    @classmethod
    def load(cls, directory: Path) -> "Overlay":
        meta = json.loads((directory / "overlay.json").read_text())
        files = {rel: (directory / "files" / rel).read_bytes() for rel in meta["files"]}
        overlay = cls(paths=meta["paths"], files=files, policy=meta["policy"], source=meta.get("source", ""))
        if overlay.hash != meta["hash"]:
            raise OverlayError(f"{directory} does not match its recorded hash; rebuild it")
        return overlay


def clean_paths(spec: str) -> list[str]:
    """Comma-separated repository paths, checked to stay inside the repository."""
    paths = []
    for raw in spec.split(","):
        raw = raw.strip()
        if raw.startswith("/"):
            raise OverlayError(f"--files takes paths inside the repository, not {raw!r}")
        raw = raw.rstrip("/")
        if not raw:
            continue
        p = PurePosixPath(raw)
        if ".." in p.parts or raw in (".", ".git") or p.parts[0] == ".git":
            raise OverlayError(f"--files takes paths inside the repository, not {raw!r}")
        paths.append(str(p))
    if not paths:
        raise OverlayError("--files needs at least one path, e.g. --files CLAUDE.md,.claude")
    return paths


def resolve(spec: str, paths: list[str], source_repo: Path, policy: str = "replace") -> Overlay:
    """One side's files: from a directory on disk if `spec` is one, else from git ref `spec`."""
    if policy not in POLICIES:
        raise OverlayError(f"policy must be one of {', '.join(POLICIES)}")
    where = Path(spec).expanduser()
    files: dict[str, bytes] = {}
    if where.is_dir():
        for rel in paths:
            found = where / rel
            if found.is_file():
                files[rel] = found.read_bytes()
            elif found.is_dir():
                for f in sorted(found.rglob("*")):
                    if f.is_file() and ".git" not in f.relative_to(where).parts:
                        files[str(f.relative_to(where).as_posix())] = f.read_bytes()
        return Overlay(paths, files, policy, source=str(where.resolve()))
    check = subprocess.run(["git", "-C", str(source_repo), "rev-parse", "--verify", "--quiet", f"{spec}^{{commit}}"],
                           capture_output=True, text=True)
    if check.returncode:
        raise OverlayError(f"{spec!r} is neither a directory nor a git ref in {source_repo}")
    commit = check.stdout.strip()
    listed = subprocess.run(["git", "-C", str(source_repo), "ls-tree", "-r", "--name-only", commit, "--", *paths],
                            capture_output=True, text=True, check=True).stdout.split("\n")
    for rel in filter(None, listed):
        files[rel] = subprocess.run(["git", "-C", str(source_repo), "show", f"{commit}:{rel}"],
                                    capture_output=True, check=True).stdout
    return Overlay(paths, files, policy, source=f"{spec} ({commit[:12]})")
