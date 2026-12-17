import json
import os
import sys
import time
from pathlib import Path

import pytest

from studio.jobs import JobQueue

FAKE = str(Path(__file__).with_name("fake_engine.py"))


def argv(job):
    a = [sys.executable, FAKE, "--out", job["output"], "--sleep", str(job.get("sleep", 0.05))]
    return a + (["--fail"] if job.get("fail") else [])


def wait(q, cond, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError("timeout: " + json.dumps(q.snapshot()["jobs"], default=str)[:500])


def job(tmp_path, name, **kw):
    return {"engine": "flux2", "prompt": "p", "seed": 1, "width": 64, "height": 64,
            "output": str(tmp_path / f"{name}.png"), **kw}


@pytest.fixture
def q(tmp_path):
    done = []
    qq = JobQueue(tmp_path / "jobs.json", argv, on_done=done.append)
    qq.done_list = done
    qq.start()
    yield qq
    qq.stop()


def status(q, jid):
    return next(j for j in q.snapshot()["jobs"] if j["id"] == jid)


def test_jobs_run_one_at_a_time(q, tmp_path):
    a = q.submit(job(tmp_path, "a", sleep=0.2))
    b = q.submit(job(tmp_path, "b", sleep=0.2))
    wait(q, lambda: status(q, b["id"])["status"] == "done")
    a_end = float((tmp_path / "a.png").read_text().split()[1])
    b_start = float((tmp_path / "b.png").read_text().split()[0])
    assert a_end <= b_start
    assert [j["id"] for j in q.done_list] == [a["id"], b["id"]]


def test_progress_sidecar_and_peak(q, tmp_path):
    a = q.submit(job(tmp_path, "a", refs=[]))
    wait(q, lambda: status(q, a["id"])["status"] == "done")
    s = status(q, a["id"])
    assert s["progress"] == [3, 3]
    assert s["peak_gb"] >= 1.25
    side = json.loads((tmp_path / "a.json").read_text())
    assert side["seed"] == 1 and side["argv"][1] == FAKE and side["engine"] == "flux2"
    assert side["seconds"] >= 0 and side["width"] == 64


def test_cancel_running_kills_process(q, tmp_path):
    a = q.submit(job(tmp_path, "a", sleep=5))
    wait(q, lambda: status(q, a["id"])["status"] == "running" and status(q, a["id"]).get("pid"))
    pid = status(q, a["id"])["pid"]
    assert q.cancel(a["id"])
    wait(q, lambda: status(q, a["id"])["status"] == "cancelled")
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    b = q.submit(job(tmp_path, "b"))
    wait(q, lambda: status(q, b["id"])["status"] == "done")


def test_cancel_queued(q, tmp_path):
    a = q.submit(job(tmp_path, "a", sleep=1))
    b = q.submit(job(tmp_path, "b"))
    assert q.cancel(b["id"])
    assert status(q, b["id"])["status"] == "cancelled"
    q.cancel(a["id"])


def test_missing_ref_fails_with_thai_message(q, tmp_path):
    a = q.submit(job(tmp_path, "a", refs=[str(tmp_path / "nope.png")]))
    wait(q, lambda: status(q, a["id"])["status"] == "failed")
    assert "ภาพอ้างอิงยังไม่พร้อม" in status(q, a["id"])["error"]


def test_engine_failure_keeps_error_tail(q, tmp_path):
    a = q.submit(job(tmp_path, "a", fail=True))
    wait(q, lambda: status(q, a["id"])["status"] == "failed")
    assert "boom" in status(q, a["id"])["error"]
    assert q.done_list == []


def test_restart_requeues_running_job(tmp_path):
    p = tmp_path / "jobs.json"
    p.write_text(json.dumps({"jobs": [{"id": "x", "status": "running", "engine": "flux2",
                                       "output": str(tmp_path / "x.png")}], "durations": {}}))
    q = JobQueue(p, argv)
    assert status(q, "x")["status"] == "queued"


def test_eta_uses_defaults_for_queued(tmp_path):
    q = JobQueue(tmp_path / "jobs.json", argv)
    q.submit(job(tmp_path, "a"))
    q.submit({**job(tmp_path, "b"), "engine": "zimage"})
    assert q.snapshot()["eta_s"] == 120 + 130


def test_done_status_only_after_on_done_finished(tmp_path):
    finished = []

    def slow_on_done(job):
        time.sleep(0.4)
        finished.append(job["id"])

    q = JobQueue(tmp_path / "jobs.json", argv, on_done=slow_on_done)
    q.start()
    try:
        a = q.submit(job(tmp_path, "a"))
        wait(q, lambda: status(q, a["id"])["status"] == "done")
        assert finished == [a["id"]]
    finally:
        q.stop()


def test_stopping_server_requeues_running_job(tmp_path):
    q = JobQueue(tmp_path / "jobs.json", argv)
    q.start()
    a = q.submit(job(tmp_path, "a", sleep=5))
    wait(q, lambda: status(q, a["id"])["status"] == "running" and status(q, a["id"]).get("pid"))
    q.stop()
    assert status(q, a["id"])["status"] == "queued"
    q2 = JobQueue(tmp_path / "jobs.json", argv)
    assert status(q2, a["id"])["status"] == "queued"


def test_missing_engine_binary_fails_job_and_queue_keeps_going(tmp_path):
    def bad_then_good(j):
        return ["/nonexistent/mflux"] if j.get("bad") else argv(j)

    q = JobQueue(tmp_path / "jobs.json", bad_then_good)
    q.start()
    try:
        a = q.submit(job(tmp_path, "a", bad=True))
        b = q.submit(job(tmp_path, "b"))
        wait(q, lambda: status(q, b["id"])["status"] == "done")
        assert status(q, a["id"])["status"] == "failed"
        assert "เปิดโปรแกรมสร้างภาพไม่ได้" in status(q, a["id"])["error"]
    finally:
        q.stop()


def test_cancel_before_process_starts_never_runs_model(tmp_path):
    def slow_argv(j):
        time.sleep(0.6)  # the gap between "running" and the process existing
        return argv(j)

    q = JobQueue(tmp_path / "jobs.json", slow_argv)
    q.start()
    try:
        a = q.submit(job(tmp_path, "a", sleep=5))
        wait(q, lambda: status(q, a["id"])["status"] == "running")
        q.cancel(a["id"])
        wait(q, lambda: status(q, a["id"])["status"] == "cancelled", timeout=4)
    finally:
        q.stop()


def test_load_kills_orphan_model_process_from_previous_run(tmp_path):
    import subprocess
    out = str(tmp_path / "o.png")
    proc = subprocess.Popen([sys.executable, FAKE, "--out", out, "--sleep", "5"], start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (tmp_path / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "x", "status": "running", "engine": "flux2", "output": out, "pid": proc.pid}], "durations": {}}))
    JobQueue(tmp_path / "jobs.json", argv)
    proc.wait(timeout=5)
    assert proc.returncode is not None


def test_load_leaves_unrelated_process_with_reused_pid(tmp_path):
    import subprocess
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
    (tmp_path / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "x", "status": "running", "engine": "flux2", "output": str(tmp_path / "o.png"), "pid": proc.pid}],
        "durations": {}}))
    JobQueue(tmp_path / "jobs.json", argv)
    assert proc.poll() is None
    proc.kill()


def test_kill_tree_on_exited_unreaped_process_is_safe():
    import subprocess
    from studio.jobs import _kill_tree
    p = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    time.sleep(0.5)  # exited but not yet reaped (zombie group leader)
    _kill_tree(p)
    _kill_tree(p)


def test_flux3_has_its_own_eta_default():
    from studio.jobs import DEFAULT_SECONDS
    assert 300 <= DEFAULT_SECONDS["flux3"] <= 600


def test_prepare_runs_in_queue_before_argv(tmp_path):
    import sys
    from studio.jobs import JobQueue
    seen = []
    fake = str(Path(__file__).with_name("fake_engine.py"))

    def prepare(job):
        job["prompt"] = "translated"

    def argv(job):
        seen.append(job["prompt"])
        return [sys.executable, fake, "--out", job["output"], "--sleep", "0.01"]
    q = JobQueue(tmp_path / "jobs.json", argv, prepare=prepare)
    q.start()
    try:
        q.submit({"engine": "flux3", "prompt": "thai", "output": str(tmp_path / "o.png"), "seed": 1})
        for _ in range(200):
            if q.snapshot()["jobs"][0]["status"] == "done":
                break
            time.sleep(0.05)
        assert seen == ["translated"]
        assert q.snapshot()["jobs"][0]["prompt"] == "translated"
    finally:
        q.stop()


def test_notifies_once_when_batch_finishes(tmp_path):
    said = []
    q = JobQueue(tmp_path / "jobs.json", argv, notify=lambda title, body: said.append((title, body)), notify_min_s=0)
    q.start()
    try:
        a = q.submit(job(tmp_path, "a"))
        b = q.submit(job(tmp_path, "b", fail=True))
        wait(q, lambda: status(q, b["id"])["status"] == "failed" and len(said) == 1)
        time.sleep(0.3)
        assert len(said) == 1
        assert "1" in said[0][1] and "ไม่สำเร็จ" in said[0][1]
        assert status(q, a["id"])["status"] == "done"
    finally:
        q.stop()


def test_short_batches_do_not_notify(tmp_path):
    said = []
    q = JobQueue(tmp_path / "jobs.json", argv, notify=lambda t, b: said.append(b), notify_min_s=60)
    q.start()
    try:
        a = q.submit(job(tmp_path, "a"))
        wait(q, lambda: status(q, a["id"])["status"] == "done")
        time.sleep(0.3)
        assert said == []
    finally:
        q.stop()


def test_cancel_all_cancels_queued_and_running(q, tmp_path):
    a = q.submit(job(tmp_path, "a", sleep=0.5))
    b = q.submit(job(tmp_path, "b"))
    c = q.submit(job(tmp_path, "c"))
    wait(q, lambda: status(q, a["id"])["status"] == "running")
    assert q.cancel_all() == 3
    wait(q, lambda: status(q, a["id"])["status"] == "cancelled")
    assert status(q, b["id"])["status"] == status(q, c["id"])["status"] == "cancelled"
