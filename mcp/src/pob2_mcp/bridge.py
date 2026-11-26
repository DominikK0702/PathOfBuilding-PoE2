"""Lifecycle and request/response handling for the headless PoB bridge process."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from pathlib import Path
from typing import Any

from .config import data_dir

STARTUP_TIMEOUT = 60.0


class BridgeError(Exception):
    def __init__(self, type: str, message: str, traceback: str | None = None):
        super().__init__(f"{type}: {message}")
        self.type = type
        self.message = message
        self.traceback = traceback


class PobBridge:
    """Owns one long-lived `luajit bridge.lua` child. One request at a time."""

    def __init__(self, repo_root: Path, timeout: float = 60.0):
        self.repo_root = Path(repo_root)
        self.timeout = timeout
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._lock = threading.RLock()
        self._next_id = 0
        self._log = None
        self.generation = 0  # incremented on every (re)spawn; a new process has an empty build

    # -- lifecycle -------------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return
            env = dict(os.environ)
            env["LUA_PATH"] = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;;"
            if self._log is None:
                self._log = open(data_dir() / "bridge.log", "a", encoding="utf-8")
            self._lines = queue.Queue()
            self.generation += 1
            self._proc = subprocess.Popen(
                ["luajit", str(self.repo_root / "mcp" / "bridge" / "bridge.lua")],
                cwd=self.repo_root / "src",
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._log,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
            threading.Thread(target=self._reader, args=(self._proc, self._lines), daemon=True).start()
            first = self._read_line(STARTUP_TIMEOUT)
            if first is None:
                self._kill()
                raise BridgeError("StartupError", "PoB bridge did not start (see bridge.log)")
            try:
                ready = json.loads(first)
            except ValueError:
                self._kill()
                raise BridgeError("StartupError", f"unexpected output from PoB at startup: {first[:200]!r}") from None
            if not ready.get("ready"):
                self._kill()
                raise BridgeError("StartupError", str(ready.get("error")))

    def restart(self) -> None:
        with self._lock:
            self._kill()
            self.start()

    def close(self) -> None:
        with self._lock:
            self._kill()
            if self._log:
                self._log.close()
                self._log = None

    def _kill(self) -> None:
        if self._proc:
            try:
                self._proc.kill()
                self._proc.wait(timeout=5)
            except Exception:
                pass
            self._proc = None

    @staticmethod
    def _reader(proc: subprocess.Popen, lines: queue.Queue) -> None:
        assert proc.stdout
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    def _read_line(self, timeout: float) -> str | None:
        try:
            return self._lines.get(timeout=timeout)
        except queue.Empty:
            return None

    # -- requests --------------------------------------------------------
    def call(self, cmd: str, **args: Any) -> Any:
        with self._lock:
            self.start()
            assert self._proc and self._proc.stdin
            self._next_id += 1
            req_id = self._next_id
            try:
                self._proc.stdin.write(json.dumps({"id": req_id, "cmd": cmd, "args": args}) + "\n")
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError):
                self._kill()
                raise BridgeError("BridgeDied", "PoB bridge process died; it will restart on the next call")
            while True:
                line = self._read_line(self.timeout)
                if line is None:
                    try:
                        self._proc.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        pass
                    died = self._proc.poll() is not None
                    self._kill()
                    if died:
                        raise BridgeError("BridgeDied", f"PoB bridge crashed during '{cmd}'; it will restart on the next call")
                    raise BridgeError("Timeout", f"'{cmd}' took longer than {self.timeout:.0f}s; PoB was restarted")
                resp = json.loads(line)
                if resp.get("id") != req_id:
                    continue  # stale reply from an earlier, abandoned request
                if resp.get("ok"):
                    return resp.get("result")
                err = resp.get("error") or {}
                raise BridgeError(err.get("type", "Error"), err.get("message", ""), err.get("traceback"))
