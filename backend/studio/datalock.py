"""One server per stories folder: the old start.command server and the installed app must not write the same
stories at once. The lock is an flock on a file in the folder, so it goes away by itself when a server stops or
crashes."""
import fcntl
import os
from pathlib import Path

NAME = ".studio.lock"


class Busy(Exception):
    def __init__(self, pid: int | None):
        super().__init__(f"stories folder in use by pid {pid}")
        self.pid = pid


def acquire(data_dir: Path):
    """Hold the folder's lock for as long as the returned file stays open; Busy if another server holds it."""
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    f = open(Path(data_dir) / NAME, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.seek(0)
        txt = f.read().strip()
        f.close()
        raise Busy(int(txt) if txt.isdigit() else None)
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()))
    f.flush()
    return f


def busy_message(pid: int | None) -> str:
    return ("Story Studio อีกตัวกำลังใช้เรื่องและตัวละครชุดนี้อยู่"
            f"{f' (โปรเซส {pid})' if pid else ''} ปิดตัวนั้นก่อน (หน้าต่าง start.command หรือแอป Story Studio) "
            "แล้วเปิดใหม่ เพื่อไม่ให้สองตัวเขียนข้อมูลชนกัน")
