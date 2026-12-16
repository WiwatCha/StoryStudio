"""Read progress and peak memory from engine output."""
import re

_BAR = re.compile(r"\|\s*(\d+)/(\d+)\s*\[")
_PEAK = re.compile(r"[Pp]eak (?:MLX|Metal) memory:?\s*([\d.]+)\s*GB")


def parse(line: str) -> tuple[int, int] | None:
    if "Fetching" in line:
        return None
    m = _BAR.search(line)
    return (int(m.group(1)), int(m.group(2))) if m else None


def peak_gb(text: str) -> float | None:
    vals = [float(v) for v in _PEAK.findall(text)]
    return max(vals) if vals else None
