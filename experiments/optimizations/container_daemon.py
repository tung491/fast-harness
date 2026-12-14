#!/usr/bin/env python3
"""Persistent in-container JSON-RPC worker for fast_harness (Proposals #3, #6).

Runs inside the Terminal-Bench container via a single `docker exec -i` connection.
Protocol: newline-delimited JSON on stdin/stdout.
- Request:  {"id": int, "op": str, ...}
- Stream:   {"id": int, "stream": true, "b64": str}
- Response: {"id": int, "ok": bool, ...}

Compatibility: pure Python 3 stdlib, compatible with Python 3.7+.
"""
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid

MAX_INDEX_FILES = 5000
MAX_INDEX_BYTES = 50 * 1024 * 1024
MAX_FILE_CACHE_BYTES = 2 * 1024 * 1024
SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
    ".cache",
}
MUTATING_BASH_RE = re.compile(
    r"(?:^|[;&|(\s])("
    r"rm|mv|cp|mkdir|rmdir|touch|chmod|chown|chgrp|ln|install|truncate|"
    r"tee|dd|sed\s+-i|perl\s+-i|python[0-9.]*\s+-c|patch|"
    r"git\s+(?:add|commit|checkout|reset|clean|rebase|merge|apply|stash|rm|mv)|"
    r"apt|apt-get|dpkg|pip|pip3|npm|yarn|pnpm|make|cmake|ninja|cargo|gcc|g\+\+|"
    r"tar|unzip|gunzip|gzip|bzip2|xz|sqlite3"
    r")\b|(?:^|[^0-9])>{1,2}",
    re.IGNORECASE,
)


def _b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _b64d(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii")) if s else b""


def _is_binary(raw: bytes) -> bool:
    if not raw:
        return False
    if b"\x00" in raw[:4096]:
        return True
    return False


class Daemon:
    def __init__(self, root_cwd: str, warm_cache: bool, warm_index: bool):
        self.root_cwd = root_cwd or "/"
        self.warm_cache = warm_cache
        self.warm_index = warm_index

        self.stdout_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.shell_lock = threading.Lock()
        self.proc_lock = threading.Lock()

        self.file_cache = {}  # path -> (mtime_ns, bytes)
        self.text_index = {}  # path -> list[str]
        self.index_bytes = 0
        self.index_built = False
        self.index_build_ms = 0.0
        self.index_dirty = False

        self.active_procs = {}  # req_id -> Popen
        self.persistent_proc = None
        self.persistent_cwd = self.root_cwd

        if self.warm_index:
            self._build_index()

    def send(self, obj: dict) -> None:
        line = json.dumps(obj, separators=(",", ":")) + "\n"
        with self.stdout_lock:
            sys.stdout.write(line)
            sys.stdout.flush()

    def _invalidate_cache(self, path=None):
        with self.state_lock:
            if path is None:
                self.file_cache.clear()
                if self.warm_index:
                    self.index_dirty = True
            else:
                norm = os.path.normpath(path)
                self.file_cache.pop(norm, None)
                self.file_cache.pop(path, None)
                if self.warm_index:
                    self._refresh_index_file(norm)

    def _refresh_index_file(self, path: str):
        if not self.warm_index:
            return
        if path in self.text_index:
            old_len = sum(len(l) + 1 for l in self.text_index[path])
            self.index_bytes = max(0, self.index_bytes - old_len)
            del self.text_index[path]
        if not os.path.isfile(path):
            return
        try:
            st = os.stat(path)
            if st.st_size > MAX_FILE_CACHE_BYTES:
                return
            with open(path, "rb") as f:
                raw = f.read()
            if _is_binary(raw):
                return
            text = raw.decode("utf-8", errors="replace")
            if self.index_bytes + len(text) <= MAX_INDEX_BYTES and len(self.text_index) < MAX_INDEX_FILES:
                self.text_index[path] = text.splitlines()
                self.index_bytes += len(text)
        except OSError:
            pass

    def _build_index(self):
        t0 = time.monotonic()
        new_index = {}
        total_bytes = 0
        count = 0
        root = self.root_cwd if os.path.isdir(self.root_cwd) else "/"
        if root != "/":
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
                for fn in filenames:
                    if count >= MAX_INDEX_FILES or total_bytes >= MAX_INDEX_BYTES:
                        break
                    fp = os.path.normpath(os.path.join(dirpath, fn))
                    try:
                        st = os.stat(fp)
                        if st.st_size > MAX_FILE_CACHE_BYTES:
                            continue
                        with open(fp, "rb") as f:
                            raw = f.read()
                        if _is_binary(raw):
                            continue
                        text = raw.decode("utf-8", errors="replace")
                        new_index[fp] = text.splitlines()
                        total_bytes += len(text)
                        count += 1
                    except OSError:
                        continue
                if count >= MAX_INDEX_FILES or total_bytes >= MAX_INDEX_BYTES:
                    break
        with self.state_lock:
            self.text_index = new_index
            self.index_bytes = total_bytes
            self.index_built = True
            self.index_dirty = False
            self.index_build_ms = round((time.monotonic() - t0) * 1000.0, 3)

    def _ensure_persistent_shell(self):
        if self.persistent_proc is not None and self.persistent_proc.poll() is None:
            return self.persistent_proc
        cwd = self.root_cwd if os.path.isdir(self.root_cwd) else "/"
        proc = subprocess.Popen(
            ["bash", "--noprofile", "--norc", "-s"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=cwd,
            preexec_fn=os.setsid,
            bufsize=0,
        )
        self.persistent_proc = proc
        self.persistent_cwd = cwd
        return proc

    def _kill_proc_group(self, proc):
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def op_ping(self, req_id: int, _req: dict):
        self.send(
            {
                "id": req_id,
                "ok": True,
                "pid": os.getpid(),
                "warm_cache": self.warm_cache,
                "warm_index": self.warm_index,
                "indexed_files": len(self.text_index),
                "index_build_ms": self.index_build_ms,
            }
        )

    def op_read_file(self, req_id: int, req: dict):
        path = os.path.normpath(req["path"])
        try:
            st = os.stat(path)
            mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))
            if self.warm_cache:
                with self.state_lock:
                    cached = self.file_cache.get(path)
                    if cached is not None and cached[0] == mtime_ns:
                        self.send({"id": req_id, "ok": True, "b64": _b64e(cached[1]), "cache_hit": True})
                        return
            with open(path, "rb") as f:
                raw = f.read()
            if self.warm_cache and len(raw) <= MAX_FILE_CACHE_BYTES:
                with self.state_lock:
                    self.file_cache[path] = (mtime_ns, raw)
            self.send({"id": req_id, "ok": True, "b64": _b64e(raw), "cache_hit": False})
        except Exception as exc:
            self.send({"id": req_id, "ok": False, "error": str(exc)})

    def op_access(self, req_id: int, req: dict):
        path = os.path.normpath(req["path"])
        if os.access(path, os.R_OK):
            self.send({"id": req_id, "ok": True})
        else:
            self.send({"id": req_id, "ok": False, "error": f"not readable: {path}"})

    def op_write_file(self, req_id: int, req: dict):
        path = os.path.normpath(req["path"])
        raw = _b64d(req.get("b64", ""))
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "wb") as f:
                f.write(raw)
            self._invalidate_cache(path)
            self.send({"id": req_id, "ok": True})
        except Exception as exc:
            self.send({"id": req_id, "ok": False, "error": str(exc)})

    def op_mkdir(self, req_id: int, req: dict):
        path = os.path.normpath(req["path"])
        try:
            os.makedirs(path, exist_ok=True)
            self.send({"id": req_id, "ok": True})
        except Exception as exc:
            self.send({"id": req_id, "ok": False, "error": str(exc)})

    def op_warm_search(self, req_id: int, req: dict):
        query = req.get("query", "")
        subpath = req.get("path")
        max_results = int(req.get("max_results") or 50)
        is_regex = bool(req.get("regex", False))
        if not query:
            self.send({"id": req_id, "ok": False, "error": "empty query"})
            return
        if self.warm_index and self.index_dirty:
            self._build_index()
        if is_regex:
            try:
                pat = re.compile(query)
            except re.error as exc:
                self.send({"id": req_id, "ok": False, "error": f"invalid regex: {exc}"})
                return
        else:
            pat = None
        prefix = os.path.normpath(subpath) if subpath else None
        matches = []
        with self.state_lock:
            items = list(self.text_index.items())
        for fp, lines in sorted(items):
            if prefix and not (fp == prefix or fp.startswith(prefix.rstrip("/") + "/")):
                continue
            for idx, line in enumerate(lines, 1):
                hit = bool(pat.search(line)) if pat is not None else (query in line)
                if hit:
                    matches.append(f"{fp}:{idx}:{line[:240]}")
                    if len(matches) >= max_results:
                        break
            if len(matches) >= max_results:
                break
        self.send(
            {
                "id": req_id,
                "ok": True,
                "matches": matches,
                "indexed_files": len(items),
                "truncated": len(matches) >= max_results,
            }
        )

    def _run_ephemeral_bash(self, req_id: int, command: str, cwd: str, timeout_s):
        run_cwd = cwd if cwd and os.path.isdir(cwd) else (self.root_cwd if os.path.isdir(self.root_cwd) else "/")
        proc = subprocess.Popen(
            ["bash", "-lc", command],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=run_cwd,
            preexec_fn=os.setsid,
            bufsize=0,
        )
        with self.proc_lock:
            self.active_procs[req_id] = proc
        timed_out = False
        timer = None
        if timeout_s and float(timeout_s) > 0:
            def _on_to():
                nonlocal timed_out
                timed_out = True
                self._kill_proc_group(proc)
            timer = threading.Timer(float(timeout_s), _on_to)
            timer.daemon = True
            timer.start()
        try:
            while True:
                chunk = proc.stdout.read(8192)
                if not chunk:
                    break
                self.send({"id": req_id, "stream": True, "b64": _b64e(chunk)})
            code = proc.wait()
        finally:
            if timer:
                timer.cancel()
            with self.proc_lock:
                self.active_procs.pop(req_id, None)
        if MUTATING_BASH_RE.search(command):
            self._invalidate_cache(None)
        if timed_out:
            self.send({"id": req_id, "ok": False, "timeout": True, "error": f"timeout:{timeout_s}"})
        else:
            self.send({"id": req_id, "ok": True, "exitCode": code, "persistent_shell": False})

    def _run_persistent_bash(self, req_id: int, command: str, cwd: str, timeout_s):
        with self.shell_lock:
            proc = self._ensure_persistent_shell()
            with self.proc_lock:
                self.active_procs[req_id] = proc
            token = uuid.uuid4().hex
            end_marker = f"__FH_END_{token}:"
            end_marker_b = end_marker.encode("ascii")
            run_cwd = cwd if cwd and os.path.isdir(cwd) else self.root_cwd
            # Encode command in base64 so arbitrary quoting/newlines work cleanly in persistent shell
            cmd_b64 = _b64e(command.encode("utf-8"))
            script = (
                f"cd {json.dumps(run_cwd)} 2>/dev/null || true\n"
                f"eval \"$(printf '%s' '{cmd_b64}' | base64 -d)\" </dev/null\n"
                f"__fh_rc=$?\n"
                f"printf '\\n{end_marker}%d__\\n' \"$__fh_rc\"\n"
            ).encode("utf-8")

            timed_out = False
            timer = None
            if timeout_s and float(timeout_s) > 0:
                def _on_to():
                    nonlocal timed_out
                    timed_out = True
                    self._kill_proc_group(proc)
                timer = threading.Timer(float(timeout_s), _on_to)
                timer.daemon = True
                timer.start()

            exit_code = None
            buf = b""
            try:
                proc.stdin.write(script)
                proc.stdin.flush()
                while True:
                    line = proc.stdout.readline()
                    if not line:
                        break
                    idx = line.find(end_marker_b)
                    if idx != -1:
                        prefix = line[:idx]
                        if prefix.endswith(b"\n"):
                            prefix = prefix[:-1]
                        if prefix:
                            self.send({"id": req_id, "stream": True, "b64": _b64e(prefix)})
                        tail = line[idx + len(end_marker_b):]
                        m = re.match(rb"(\d+)__", tail)
                        exit_code = int(m.group(1)) if m else 0
                        break
                    self.send({"id": req_id, "stream": True, "b64": _b64e(line)})
            except Exception as exc:
                self._kill_proc_group(proc)
                self.persistent_proc = None
                if timer:
                    timer.cancel()
                with self.proc_lock:
                    self.active_procs.pop(req_id, None)
                self.send({"id": req_id, "ok": False, "error": str(exc)})
                return
            finally:
                if timer:
                    timer.cancel()
                with self.proc_lock:
                    self.active_procs.pop(req_id, None)

            if timed_out or exit_code is None:
                self._kill_proc_group(proc)
                self.persistent_proc = None
                if MUTATING_BASH_RE.search(command):
                    self._invalidate_cache(None)
                if timed_out:
                    self.send({"id": req_id, "ok": False, "timeout": True, "error": f"timeout:{timeout_s}"})
                else:
                    self.send({"id": req_id, "ok": False, "error": "persistent shell exited unexpectedly"})
                return

            if MUTATING_BASH_RE.search(command):
                self._invalidate_cache(None)
            self.send({"id": req_id, "ok": True, "exitCode": exit_code, "persistent_shell": True})

    def op_bash(self, req_id: int, req: dict):
        command = req["command"]
        cwd = req.get("cwd") or self.root_cwd
        timeout_s = req.get("timeout")
        persistent = bool(req.get("persistent", False))
        # If persistent shell is requested AND free, use it; if already locked by a concurrent job, run ephemeral so we never deadlock.
        if persistent and not self.shell_lock.locked():
            self._run_persistent_bash(req_id, command, cwd, timeout_s)
        else:
            self._run_ephemeral_bash(req_id, command, cwd, timeout_s)

    def op_kill(self, req_id: int, req: dict):
        target_id = req.get("target_id")
        with self.proc_lock:
            proc = self.active_procs.get(target_id)
        if proc is not None:
            self._kill_proc_group(proc)
            if proc is self.persistent_proc:
                self.persistent_proc = None
        self.send({"id": req_id, "ok": True})

    def handle(self, req: dict):
        req_id = req["id"]
        op = req["op"]
        if op == "ping":
            self.op_ping(req_id, req)
        elif op == "read_file":
            self.op_read_file(req_id, req)
        elif op == "access":
            self.op_access(req_id, req)
        elif op == "write_file":
            self.op_write_file(req_id, req)
        elif op == "mkdir":
            self.op_mkdir(req_id, req)
        elif op == "warm_search":
            self.op_warm_search(req_id, req)
        elif op == "bash":
            self.op_bash(req_id, req)
        elif op == "kill":
            self.op_kill(req_id, req)
        elif op == "shutdown":
            self.shutdown()
            self.send({"id": req_id, "ok": True})
            os._exit(0)
        else:
            self.send({"id": req_id, "ok": False, "error": f"unknown op: {op}"})

    def shutdown(self):
        with self.proc_lock:
            procs = list(self.active_procs.values())
        for p in procs:
            self._kill_proc_group(p)
        if self.persistent_proc is not None:
            self._kill_proc_group(self.persistent_proc)
            self.persistent_proc = None


def main():
    root_cwd = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("FH_REMOTE_CWD", "/")
    warm_cache = os.environ.get("FH_WARM_CACHE", "0") == "1"
    warm_index = os.environ.get("FH_WARM_INDEX", "0") == "1"
    daemon = Daemon(root_cwd, warm_cache, warm_index)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as exc:
            daemon.send({"id": -1, "ok": False, "error": f"bad json: {exc}"})
            continue
        t = threading.Thread(target=daemon.handle, args=(req,), daemon=True)
        t.start()
    daemon.shutdown()


if __name__ == "__main__":
    main()
