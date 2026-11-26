"""Named build XML files on disk."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_NAME = re.compile(r"^[A-Za-z0-9 _\-]{1,64}$")


class BuildStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        if not isinstance(name, str) or not _NAME.match(name) or name.strip() != name:
            raise ValueError(
                f"invalid build name {name!r}: use 1-64 letters, digits, spaces, '_' or '-'"
            )
        return self.root / f"{name}.xml"

    def list(self) -> list[str]:
        return sorted(p.stem for p in self.root.glob("*.xml") if _NAME.match(p.stem))

    def exists(self, name: str) -> bool:
        return self._path(name).is_file()

    def read(self, name: str) -> str:
        path = self._path(name)
        if not path.is_file():
            raise KeyError(f"no build named {name!r}")
        return path.read_text(encoding="utf-8")

    def mtime(self, name: str) -> float:
        path = self._path(name)
        if not path.is_file():
            raise KeyError(f"no build named {name!r}")
        return path.stat().st_mtime_ns

    def write(self, name: str, xml: str) -> None:
        path = self._path(name)
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".tmp-", suffix=".xml")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(xml)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def copy(self, src: str, dst: str, overwrite: bool = False) -> None:
        xml = self.read(src)
        if self.exists(dst) and not overwrite:
            raise FileExistsError(f"build {dst!r} already exists")
        self.write(dst, xml)

    def delete(self, name: str) -> None:
        path = self._path(name)
        if not path.is_file():
            raise KeyError(f"no build named {name!r}")
        path.unlink()
