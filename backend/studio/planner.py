"""Story idea -> list of shots, by the local LLM in LM Studio.

Runs as a queue job (`python planner.py IN.json OUT.plan`) so it never overlaps an image or video model:
`lms load` the model under our own identifier, ask once (one retry if the answer is not valid JSON), unload.
Standard library only, so the queue can run this file directly.
"""
import json
import re
import signal
import subprocess
import sys
import urllib.request

IDENT = "studio-planner"
SIZES = {"close": "close", "close-up": "close", "ใกล้": "close", "medium": "medium", "medium shot": "medium",
         "กลาง": "medium", "wide": "wide", "wide shot": "wide", "ไกล": "wide", "back": "back", "ด้านหลัง": "back",
         "over-the-shoulder": "back"}
LIGHTING = ("soft_day", "golden_side", "window", "indoor_warm", "night_city", "neon")
CAMERAS = ("static", "push", "pull", "pan", "track")

SYSTEM = """You are a storyboard artist for short videos. Split the user's story into exactly {n} shots.
Characters (use these exact names): {names}.
Frame: {frame}.
Reply with JSON only: an array of {n} objects, in story order, each with:
 "character": one of the names above,
 "size": "close" | "medium" | "wide" | "back",
 "description": a short Thai summary of the shot for the user,
 "en": a detailed English image prompt for this shot WITHOUT the character's face, hair or clothes (the app adds
   those itself so the character stays identical): start with "she" or "he" and the action, then the setting with
   1-2 concrete props, camera angle and lens (e.g. eye level, 35mm), and the mood; 25-45 words,
 "lighting": one of {lighting} (light the face from the front or side, never backlit; shots in the same
   place and time of day use the same lighting),
 "camera": one of {cameras} (static, slow push-in, slow pull-back, slow pan, tracking),
 "motion": English, what moves during the clip in time order from second 0, observable physical actions only;
   call the character "she" or "he", never by name,
 "duration": seconds, 2 to 8.
No text outside the JSON."""


def messages(idea: str, chars: list[dict], n: int, aspect: str, redo: dict | None = None) -> list[dict]:
    names = ", ".join(f'{c["name"]} ({c.get("look") or "no description"})' for c in chars)
    frame = "vertical 9:16 for phones" if aspect == "9:16" else "horizontal 16:9"
    system = SYSTEM.format(n=n, names=names, frame=frame, lighting=", ".join(LIGHTING), cameras=", ".join(CAMERAS))
    user = f"Story ({n} shots):\n{idea.strip()}"
    if redo:  # one shot again, fitting between its neighbours
        ctx = "\n".join(f"Shot {i + 1}: {t}" for i, t in enumerate(redo.get("context") or []))
        user = (f"Story:\n{idea.strip()}\n\nThe storyboard so far:\n{ctx}\n\nWrite a new version of shot "
                f"{redo['index'] + 1} only (exactly 1 shot in the array), different from the current one."
                + (f" The user asks: {redo['note']}" if redo.get("note") else ""))
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _json_part(text: str):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    m = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("["), text.find("{")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError("โมเดลไม่ได้ตอบเป็นรายการช็อต")
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        fixed = re.sub(r",\s*([}\]])", r"\1", text[start:].replace("“", '"').replace("”", '"'))  # common slips
        try:
            data, _ = json.JSONDecoder().raw_decode(fixed)
        except json.JSONDecodeError as e:
            raise ValueError(f"คำตอบของโมเดลอ่านไม่ได้ ({e.msg})")
    if isinstance(data, dict):
        data = data.get("shots", data)
    if not isinstance(data, list):
        raise ValueError("โมเดลไม่ได้ตอบเป็นรายการช็อต")
    return data


def _key(name: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"\(.*\)\s*$", "", name)).casefold()


def _match(who: str, names: list[str]) -> str | None:
    """Small models write "Mind" for มายด์ or copy "มายด์ (young woman)": match loosely; one character takes all."""
    if len(names) == 1:
        return names[0]
    found = [n for n in names if _key(n) == _key(who)]
    return found[0] if found else None


def parse(text: str, names: list[str], n: int) -> list[dict]:
    data = _json_part(text)
    if len(data) != n:
        raise ValueError(f"โมเดลแบ่งได้ {len(data)} ช็อต แต่ขอ {n} ช็อต")
    out = []
    for i, s in enumerate(data, 1):
        if not isinstance(s, dict):
            raise ValueError(f"ช็อต {i} ไม่ถูกต้อง")
        who = _match(str(s.get("character", "")), names)
        if who is None:
            raise ValueError(f"ช็อต {i}: ไม่รู้จักตัวละคร “{s.get('character', '')}”")
        desc, en = str(s.get("description") or "").strip(), str(s.get("en") or "").strip()
        if not (desc or en):
            raise ValueError(f"ช็อต {i} ไม่มีคำบรรยาย")
        try:
            dur = int(round(float(s.get("duration") or 4)))
        except (TypeError, ValueError):
            dur = 4
        out.append({
            "character": who,
            "size": SIZES.get(str(s.get("size", "")).strip().lower(), "medium"),
            "description": desc or en, "en": en,
            "lighting": s.get("lighting") if s.get("lighting") in LIGHTING else "soft_day",
            "camera": s.get("camera") if s.get("camera") in CAMERAS else "static",
            "motion": str(s.get("motion") or "").strip(),
            "duration": max(2, min(dur, 8)),
        })
    return out


def _http_chat(url: str, body: dict) -> str:
    req = urllib.request.Request(url + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())["choices"][0]["message"].get("content") or ""


def run(cfg: dict, req: dict, chat=_http_chat, lms=subprocess.run) -> list[dict]:
    """req: {idea, characters: [{name, look}], n, aspect}. Raises ValueError with a Thai message."""
    model = cfg.get("plan_model") or cfg["translate_model"]
    names = [c["name"] for c in req["characters"]]
    n = int(req["n"])
    call = lambda *a: lms([cfg["lms_bin"], *a], capture_output=True, text=True, timeout=600)
    msgs = messages(req["idea"], req["characters"], n, req.get("aspect", "16:9"), req.get("redo"))
    loaded_here = False
    try:
        loaded_here = True  # set first: a load that fails halfway still gets unloaded; a leftover goes too
        if IDENT not in (call("ps").stdout or ""):
            call("load", model, "--identifier", IDENT, "-c", "8192", "-y")
        err = None
        for _ in range(2):  # one retry, telling the model what was wrong
            body = {"model": IDENT, "temperature": 0.4, "max_tokens": 500 * n + 400, "reasoning_effort": "none",
                    "messages": msgs}
            text = chat(cfg["llm_url"], body)
            try:
                return parse(text, names, n)
            except ValueError as e:
                err = e
                msgs = msgs + [{"role": "assistant", "content": text[:4000]},
                               {"role": "user", "content": f"That was not valid: {e}. Reply with the JSON array of "
                                                           f"exactly {n} shots only."}]
        raise err
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"เรียก LM Studio ไม่ได้ เปิดแอป LM Studio แล้วลองใหม่ ({e})")
    finally:
        if loaded_here:
            try:
                call("unload", IDENT)
            except Exception:
                pass


def _stop(signum, frame):
    raise SystemExit(1)  # cancelled from the queue: run the finally that unloads the model


def main(argv: list[str]) -> int:
    signal.signal(signal.SIGTERM, _stop)
    src, out = argv[1], argv[2]
    job = json.loads(open(src, encoding="utf-8").read())
    print("วางช็อตด้วย", job["cfg"].get("plan_model") or job["cfg"]["translate_model"], flush=True)
    try:
        shots = run(job["cfg"], job["request"])
    except ValueError as e:
        print(f"แบ่งช็อตไม่สำเร็จ: {e}", flush=True)
        return 1
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"shots": shots}, f, ensure_ascii=False, indent=2)
    print(f"ได้ {len(shots)} ช็อต", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
