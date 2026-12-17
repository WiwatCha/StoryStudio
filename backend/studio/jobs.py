"""Serial job queue: exactly one model process at a time, persisted to disk."""
import json
import os
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

import psutil

from . import progress

DEFAULT_SECONDS = {"zimage": 130, "flux2": 120, "flux3": 420, "ltx": 190, "extend": 150, "plan": 40, "export": 30, "tts": 25}
ACTIVE = ("queued", "running")


class JobQueue:
    def __init__(self, path: Path, argv_for: Callable[[dict], list[str]],
                 on_done: Callable[[dict], None] | None = None,
                 prepare: Callable[[dict], None] | None = None,
                 notify: Callable[[str, str], None] | None = None, notify_min_s: float = 60):
        self.path = Path(path)
        self.argv_for = argv_for
        self.prepare = prepare or (lambda job: None)  # runs here, never while an image model is running
        self.on_done = on_done or (lambda job: None)
        self.notify = notify or (lambda title, body: None)  # called once when a batch of work drains
        self.notify_min_s = notify_min_s  # quick batches (a few seconds) are not worth a notification
        self.batch: list[dict] = []
        self.lock = threading.RLock()
        self.wake = threading.Condition(self.lock)
        self.jobs: list[dict] = []
        self.durations: dict[str, list[float]] = {}
        self.proc: subprocess.Popen | None = None
        self.running = False
        self.thread: threading.Thread | None = None
        if self.path.exists():
            data = json.loads(self.path.read_text())
            self.jobs = data.get("jobs", [])
            self.durations = data.get("durations", {})
            for j in self.jobs:
                if j["status"] == "running":
                    _kill_orphan(j.pop("pid", None), j.get("output", ""))
                    j["status"] = "queued"
                    j["progress"] = [0, 0]

    # --- persistence -----------------------------------------------------
    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"jobs": self.jobs, "durations": self.durations}, ensure_ascii=False))
        tmp.replace(self.path)

    # --- public API ------------------------------------------------------
    def submit(self, job: dict) -> dict:
        with self.lock:
            j = {**job, "id": uuid.uuid4().hex[:10], "status": "queued", "created": time.time(),
                 "progress": [0, 0]}
            self.jobs.append(j)
            self._save()
            self.wake.notify_all()
            return dict(j)

    def cancel(self, jid: str) -> bool:
        with self.lock:
            j = self._get(jid)
            if not j or j["status"] not in ACTIVE:
                return False
            if j["status"] == "queued":
                j["status"] = "cancelled"
                self._save()
                return True
            j["cancel"] = True
            proc = self.proc
        if proc and proc.poll() is None:
            _kill_tree(proc)
        return True

    def cancel_all(self) -> int:
        with self.lock:
            ids = [j["id"] for j in self.jobs if j["status"] in ACTIVE]
            # queued first, so the worker cannot start the next one while the running one dies
            ids.sort(key=lambda i: self._get(i)["status"] == "running")
        return sum(self.cancel(i) for i in ids)

    def average(self, engine: str) -> float:
        d = self.durations.get(engine) or []
        return sum(d[-10:]) / len(d[-10:]) if d else DEFAULT_SECONDS.get(engine, 120)

    def snapshot(self) -> dict:
        with self.lock:
            cur = next((j for j in self.jobs if j["status"] == "running"), None)
            eta = 0.0
            if cur:
                eta += max(self.average(cur["engine"]) - (time.time() - cur.get("started", time.time())), 5)
            eta += sum(self.average(j["engine"]) for j in self.jobs if j["status"] == "queued")
            recent = [j for j in self.jobs if j["status"] in ACTIVE] + \
                     [j for j in self.jobs if j["status"] not in ACTIVE][-50:]
            return {"jobs": [dict(j) for j in recent], "current": dict(cur) if cur else None,
                    "queued": sum(j["status"] == "queued" for j in self.jobs), "eta_s": round(eta),
                    "avg": {e: round(self.average(e)) for e in DEFAULT_SECONDS}}

    def start(self) -> None:
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        """Shut down; a job that was running goes back to the queue and reruns on next start."""
        with self.lock:
            self.running = False
            self.wake.notify_all()
            proc = self.proc
            for j in self.jobs:
                if j["status"] == "running":
                    j["requeue"] = True
        if proc and proc.poll() is None:
            _kill_tree(proc)
        if self.thread:
            self.thread.join(timeout=10)

    # --- worker ----------------------------------------------------------
    def _get(self, jid: str) -> dict | None:
        return next((j for j in self.jobs if j["id"] == jid), None)

    def _loop(self) -> None:
        while True:
            with self.lock:
                while self.running and not any(j["status"] == "queued" for j in self.jobs):
                    self.wake.wait(0.5)
                if not self.running:
                    return
                job = next(j for j in self.jobs if j["status"] == "queued")
                job.update(status="running", started=time.time())
                self._save()
            try:
                self._run(job)
            except Exception as e:  # never let one bad job stop the queue
                with self.lock:
                    self.proc = None
                    job.pop("pid", None)
                self._fail(job, f"เกิดข้อผิดพลาด: {e}")

    def _fail(self, job: dict, msg: str) -> None:
        with self.lock:
            if job.pop("cancel", False):
                job.update(status="cancelled", finished=time.time())
            else:
                job.update(status="failed", error=msg, finished=time.time())
            self._save()
        self._ended(job)

    def _run(self, job: dict) -> None:
        refs = list(job.get("refs") or []) + [job[k] for k in ("image", "end_image", "video") if job.get(k)]
        missing = [r for r in refs if not Path(r).exists()]
        if missing:
            return self._fail(job, "ภาพอ้างอิงยังไม่พร้อม: " + ", ".join(Path(m).name for m in missing))
        self.prepare(job)
        try:
            argv = self.argv_for(job)
        except (ValueError, KeyError) as e:
            return self._fail(job, str(e))
        Path(job["output"]).parent.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        except OSError as e:
            return self._fail(job, f"เปิดโปรแกรมสร้างภาพไม่ได้ ตรวจที่อยู่โปรแกรมใน config.json ({e})")
        with self.lock:
            self.proc = proc
            job["pid"] = proc.pid
            self._save()
            # Important 2: cancel/stop that arrived before the process existed
            stop_now = job.get("cancel") or job.get("requeue") or not self.running
        if stop_now:
            _kill_tree(proc)
        peak_rss = [0.0]
        stop_poll = threading.Event()
        threading.Thread(target=_poll_rss, args=(proc.pid, peak_rss, stop_poll), daemon=True).start()
        text = self._read(proc, job)
        proc.wait()
        stop_poll.set()
        secs = time.time() - t0
        peak = max(peak_rss[0], progress.peak_gb(text) or 0.0)
        with self.lock:
            self.proc = None
            job.pop("pid", None)
            job.update(seconds=round(secs, 1), peak_gb=round(peak, 2), finished=time.time())
            ok = False
            if job.pop("requeue", False):
                job.update(status="queued", progress=[0, 0])
            elif job.pop("cancel", False):
                job["status"] = "cancelled"
            elif proc.returncode == 0 and Path(job["output"]).exists():
                ok = True
                self.durations.setdefault(job["engine"], []).append(secs)
                if job.get("sidecar", True):  # an export keeps its record outside the shared folder
                    _sidecar(job, argv)
            else:
                job["status"] = "failed"
                job["error"] = "\n".join(text.strip().splitlines()[-8:]) or f"exit {proc.returncode}"
            self._save()
        if ok:
            # status flips to done only after the result is stored, so "idle" means results are visible
            try:
                self.on_done({**job, "status": "done"})
            except Exception as e:  # a bad callback must not stop the queue
                job["error"] = f"on_done: {e}"
            with self.lock:
                job["status"] = "done"
                self._save()
        if job["status"] != "queued":
            self._ended(job)

    def _ended(self, job: dict) -> None:
        """Collect finished work; when nothing is left to run, say so once (macOS notification)."""
        with self.lock:
            self.batch.append(dict(job))
            if any(j["status"] in ACTIVE for j in self.jobs):
                return
            batch, self.batch = self.batch, []
        done = sum(j["status"] == "done" for j in batch)
        failed = [j for j in batch if j["status"] == "failed"]
        secs = sum(j.get("seconds") or 0 for j in batch)
        if not (done or failed) or (secs < self.notify_min_s and not failed):
            return
        body = f"เสร็จ {done} งาน" + (f" · ไม่สำเร็จ {len(failed)} งาน ({failed[0].get('label', '')})" if failed else "")
        try:
            self.notify("Story Studio", body)
        except Exception:
            pass

    def _read(self, proc: subprocess.Popen, job: dict) -> str:
        buf, out = b"", []
        while True:
            chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
            if not chunk:
                break
            buf += chunk
            *lines, buf = buf.replace(b"\r", b"\n").split(b"\n")
            for raw in lines:
                line = raw.decode("utf-8", "replace")
                out.append(line)
                p = progress.parse(line)
                if p:
                    with self.lock:
                        job["progress"] = list(p)
        if buf:
            out.append(buf.decode("utf-8", "replace"))
        return "\n".join(out[-400:])


def _sidecar(job: dict, argv: list[str]) -> None:
    keys = ("id", "engine", "prompt", "seed", "refs", "image", "end_image", "video", "quality", "level",
            "width", "height", "frames",
            "seconds", "peak_gb", "target")
    data = {k: job[k] for k in keys if k in job}
    data["argv"] = argv
    data["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
    Path(job["output"]).with_suffix(".json").write_text(json.dumps(data, indent=2, ensure_ascii=False))


def _poll_rss(pid: int, peak: list, stop: threading.Event) -> None:
    try:
        p = psutil.Process(pid)
    except psutil.Error:
        return
    while not stop.is_set():
        try:
            rss = sum(x.memory_info().rss for x in [p, *p.children(recursive=True)])
            peak[0] = max(peak[0], rss / 2**30)
        except psutil.Error:
            return
        stop.wait(0.5)


def _kill_orphan(pid: int | None, output: str) -> None:
    """Kill a model process left by a previous server run. The pid is trusted only if its command line
    contains this job's output path, so a reused pid of an unrelated program is never touched."""
    if not pid or not output:
        return
    try:
        if output not in " ".join(psutil.Process(pid).cmdline()):
            return
        os.killpg(pid, signal.SIGKILL)
    except (psutil.Error, ProcessLookupError, PermissionError):
        pass


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:  # already exited; killpg on a zombie group raises EPERM on macOS
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    except (ProcessLookupError, PermissionError):
        pass
