"""Prompt text and reference choice, following the recipes proven in Phase 0 (phase0.sh, phase0_r2.sh)."""

STYLE = {
    "real": "photorealistic cinematic 35mm film still, natural skin texture, sharp focus on eyes",
    "anime": "Japanese anime key visual, cel shading, clean lineart, soft painterly background, expressive large eyes",
}
STYLE_LABELS = {"real": "เหมือนจริง", "anime": "อนิเมะ"}

# key -> (Thai label, prompt phrase)
SIZES = {
    # whole head asked for: a tight crop that cut off forehead and chin made the face drift (test 2026-12-19)
    "close": ("ใกล้", "close-up, her whole head in frame with the forehead, chin and hair fully visible"),
    "medium": ("กลาง", "medium shot"),
    "wide": ("ไกล", "wide shot"),
    "back": ("ด้านหลัง", "over-the-shoulder shot seen from behind, her hairstyle clearly visible from behind"),
}

# Every preset lights the face from the front or side (Phase 0: backlit faces were lost).
LIGHTING = {
    "soft_day": ("กลางวัน แสงนุ่ม", "soft daylight, face evenly lit"),
    "golden_side": ("แดดเย็นสีทอง", "warm golden hour sunlight from the side so the face is clearly lit"),
    "window": ("แสงจากหน้าต่าง", "soft window light falling on the face"),
    "indoor_warm": ("ในร้าน ไฟอุ่น", "warm indoor lamp light from the front, face clearly lit"),
    "night_city": ("กลางคืน ไฟเมือง", "night, face softly lit from the front by a warm lamp, city lights bokeh behind"),
    "neon": ("ไฟนีออน", "pink and blue neon light, face clearly lit"),
}

VIEWS = {
    "threeq": "three-quarter view head and shoulders, smiling softly",
    "side": "head and shoulders side profile facing left",
    "full": "full body standing front view, arms relaxed, whole figure visible from head to shoes",
    "back": ("full body seen from directly behind, the hairstyle clearly visible from behind exactly as in the "
             "reference images, the plain back of the outfit with no buttons or pockets"),
}
VIEW_ORDER = ["threeq", "side", "full", "back"]  # back needs full, so it runs last

_BACKLIGHT = ("ย้อนแสง", "backlit", "backlight", "back light", "sun behind", "silhouette")


def hero_prompt(desc: str, style: str) -> str:
    return (f"{desc.strip().rstrip('.')}. Front-facing head and shoulders portrait, looking at camera, "
            f"plain light grey studio background, soft even key light. {STYLE[style]}.")


def view_prompt(view: str, style: str, identity: str = "") -> str:
    head = f"{identity.strip().rstrip('.')}. " if identity.strip() else ""
    return (f"{head}The same person from the reference images, identical face, hair and outfit. {VIEWS[view]}, "
            f"plain light grey studio background, soft even light. {STYLE[style]}. No text.")


def shot_prompt(shot: dict, identity: str, style: str) -> str:
    en = shot.get("en") or {}  # English for Thai text, filled in by the queue (studio.translate)
    desc, extra = shot["description"].strip(), shot.get("extra", "").strip()
    parts = [identity.strip().rstrip("."),
             "The same person from the reference images with identical face, hairstyle and outfit",
             f"{SIZES[shot['size']][1]}, {en.get(desc, desc).strip().rstrip('.')}",
             LIGHTING[shot["lighting"]][1]]
    if extra:
        parts.append(en.get(extra, extra))
    parts.append(STYLE[style])
    return ". ".join(parts) + ". No text."


# video: camera move (one per clip) and how much moves, as LTX prompt wording
CAMERAS = {
    "static": ("กล้องนิ่ง", "static camera, no camera movement"),
    "push": ("ดันเข้าช้าๆ", "slow push-in toward her"),
    "pull": ("ถอยออกช้าๆ", "slow pull-back revealing the place"),
    "pan": ("แพนช้าๆ", "slow pan following the action"),
    "track": ("เคลื่อนตาม", "the camera tracks alongside her"),
}
LEVELS = {
    "still": ("นิ่ง", "subtle natural motion only, gentle breathing and blinking, everything else stays calm"),
    "normal": ("ปกติ", "natural movement at a relaxed pace"),
    "action": ("แอ็กชัน", "energetic, dynamic movement with clear, fast motion"),
}


def video_prompt(shot: dict, identity: str, style: str, level: str = "normal") -> str:
    """LTX image-to-video: who, what happens in time order, one camera move, style."""
    en = shot.get("en") or {}
    desc, motion = shot["description"].strip(), (shot.get("motion") or "").strip()
    parts = [identity.strip().rstrip("."), f"{SIZES[shot['size']][1]}, {en.get(desc, desc)}"]
    if motion:
        parts.append(en.get(motion, motion).rstrip("."))
    parts += [LEVELS[level][1], CAMERAS[shot.get("camera") or "static"][1],
              f"{STYLE[style]}, the same face, hair and outfit throughout"]
    return ". ".join(parts) + "."


def select_refs(size: str, sheet: dict) -> list[str]:
    if size == "close":
        return [sheet["hero"], sheet["threeq"]]
    if size == "back":
        return [sheet["hero"], sheet["back"], sheet["full"]]
    if size in ("medium", "wide"):
        return [sheet["hero"], sheet["full"]]
    raise ValueError(f"ไม่รู้จักขนาดช็อต {size}")


def backlight_warning(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in _BACKLIGHT)
