"""Source adapters: where raw bytes come from. Adapters are read-only by construction.

``LocalDirAdapter`` serves a bundle directory, and ``HttpAdapter`` in ``http_source.py`` a read-only address. Another
tool can be added as an adapter with the same two methods, without touching the agent.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import Protocol

MAX_FILE_BYTES = 20 * 1024 * 1024


class AccessDenied(Exception):
    """A path that would leave the bundle, or a link pointing outside it."""


def keep_ends(head: bytes, tail: bytes, limit: int) -> bytes:
    """What is kept of a file over the limit: its first lines (headers) and, mostly, its newest ones.

    ``head`` is the start of the file and ``tail`` its last ``tail_bytes(limit) + 1`` bytes. Only whole lines are
    kept, so that no half line, which could be the middle of a secret, reaches the masker. A file without line ends
    in its last part is cut at the limit instead.
    """
    first_end = tail.find(b"\n")
    if first_end < 0 or first_end == len(tail) - 1:
        return head[:limit]
    head = head[: limit - tail_bytes(limit)]
    return head[: head.rfind(b"\n") + 1] + tail[first_end + 1 :]


def tail_bytes(limit: int) -> int:
    return limit - limit // 4


class SourceAdapter(Protocol):
    name: str

    def list(self) -> tuple[list[str], list[str]]:
        """Return (readable relative paths, refused paths with reasons)."""
        ...

    def read_bytes(self, relpath: str) -> tuple[bytes, bool]:
        """Return (content, truncated)."""
        ...


class LocalDirAdapter:
    def __init__(self, root: Path) -> None:
        self.root = Path(os.path.realpath(root))
        if not self.root.is_dir():
            raise FileNotFoundError(f"bundle directory not found: {root}")
        self.name = f"local:{self.root.name}"

    def _resolve(self, relpath: str) -> Path:
        if not relpath or "\x00" in relpath:
            raise AccessDenied(f"invalid path: {relpath!r}")
        pure = PurePosixPath(relpath.replace("\\", "/"))
        if pure.is_absolute() or any(part == ".." for part in pure.parts) or (pure.parts and ":" in pure.parts[0]):
            raise AccessDenied(f"path leaves the bundle: {relpath}")
        real = Path(os.path.realpath(self.root / pure))
        if os.path.commonpath([str(self.root), str(real)]) != str(self.root):
            raise AccessDenied(f"link points outside the bundle: {relpath}")
        return real

    def list(self) -> tuple[list[str], list[str]]:
        readable: list[str] = []
        refused: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for d in list(dirnames):
                full = Path(dirpath) / d
                if full.is_symlink():
                    dirnames.remove(d)
                    refused.append(f"{full.relative_to(self.root).as_posix()}: directory link not followed")
            for name in sorted(filenames):
                rel = (Path(dirpath) / name).relative_to(self.root).as_posix()
                try:
                    real = self._resolve(rel)
                except AccessDenied as exc:
                    refused.append(f"{rel}: {exc}")
                    continue
                if real.is_file():
                    readable.append(rel)
        return sorted(readable), refused

    def read_bytes(self, relpath: str) -> tuple[bytes, bool]:
        real = self._resolve(relpath)
        if not real.is_file():
            raise FileNotFoundError(relpath)
        with real.open("rb") as fh:
            data = fh.read(MAX_FILE_BYTES + 1)
            if len(data) <= MAX_FILE_BYTES:
                return data, False
            fh.seek(-(tail_bytes(MAX_FILE_BYTES) + 1), os.SEEK_END)
            tail = fh.read(tail_bytes(MAX_FILE_BYTES) + 1)
        return keep_ends(data, tail, MAX_FILE_BYTES), True
