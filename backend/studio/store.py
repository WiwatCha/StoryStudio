"""Characters and projects as JSON files under studio_data/."""
import json
import threading
import time
import uuid
from pathlib import Path


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        for d in ("characters", "projects"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.rev = 0  # bumped on every save so the browser knows to refetch

    def _file(self, kind: str, oid: str) -> Path:
        return self.root / kind / oid / f"{kind[:-1]}.json"

    def get(self, kind: str, oid: str) -> dict | None:
        f = self._file(kind, oid)
        return json.loads(f.read_text()) if f.exists() else None

    def list(self, kind: str) -> list[dict]:
        items = [json.loads(f.read_text()) for f in (self.root / kind).glob(f"*/{kind[:-1]}.json")]
        return sorted(items, key=lambda x: x.get("created", 0))

    def save(self, kind: str, obj: dict) -> dict:
        with self.lock:
            f = self._file(kind, obj["id"])
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False))
            tmp.replace(f)
            self.rev += 1
            return obj

    def update(self, kind: str, oid: str, fn) -> dict | None:
        """Read-modify-write under the lock (the queue worker updates from another thread)."""
        with self.lock:
            obj = self.get(kind, oid)
            if obj is None:
                return None
            fn(obj)
            return self.save(kind, obj)

    def new(self, kind: str, **fields) -> dict:
        return self.save(kind, {"id": uuid.uuid4().hex[:8], "created": time.time(), **fields})

    def abs(self, rel: str) -> str:
        return str(self.root / rel)

    def rel(self, path: str) -> str:
        return str(Path(path).resolve().relative_to(self.root.resolve()))
