"""Input checks shared by every engine call."""


def check_size(w: int, h: int) -> None:
    for v in (w, h):
        if v <= 0 or v % 32:
            raise ValueError(f"ขนาดภาพต้องเป็นทวีคูณของ 32 (ได้ {w}x{h})")


def check_frames(n: int) -> None:
    if n < 9 or n % 8 != 1:
        raise ValueError(f"จำนวนเฟรมวิดีโอต้องเป็น 8k+1 เช่น 25, 49, 97 (ได้ {n})")
