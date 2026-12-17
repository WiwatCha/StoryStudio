"""Thai shot text -> short English for the image models, via the local LM Studio server.

The image models read English far better than Thai (Dec 2026 test: a Thai "castle on a hill" gave a grey
backdrop, the English one gave the castle). Same approach as VN Factory: `lms load` a small model under our
own identifier, ask the OpenAI-style /chat/completions endpoint, unload again so the image model gets the RAM.
Any failure returns nothing, so the caller keeps the Thai text and the image is still made.
"""
import json
import re
import subprocess
import urllib.request
from typing import Callable

IDENT = "studio-translate"
SYSTEM = ("Translate the user's Thai scene description for an image generator into one short, concrete English "
          "sentence. Keep every object, action and place. The Thai word เธอ always means \"she\" (the character), "
          "never \"you\"; start with \"she\". Reply with the English sentence only.")

LOOK = ("Translate the user's Thai description of a character's appearance for an image generator into concise "
        "English: a comma-separated list of the person's appearance traits (age, gender, face, hair, clothes, "
        "accessories). Keep every detail, add nothing, no scene, no action. Reply with the English only.")


def has_thai(text: str) -> bool:
    return any("฀" <= ch <= "๿" for ch in text or "")


def _http_chat(url: str, body: dict) -> str:
    req = urllib.request.Request(url + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())["choices"][0]["message"].get("content") or ""


def _clean(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    return text.strip().strip('"“”').strip().rstrip(".").strip()


class Translator:
    def __init__(self, cfg: dict, run: Callable = subprocess.run, chat: Callable[[str, dict], str] | None = _http_chat):
        self.cfg, self.run, self.chat = cfg, run, chat

    def _lms(self, *args: str):
        return self.run([self.cfg["lms_bin"], *args], capture_output=True, text=True, timeout=300)

    def translate_many(self, texts: list[str], looks: list[str] = ()) -> dict[str, str]:
        """texts: scene sentences; looks: character appearance descriptions. One model load for both."""
        jobs = [(t, LOOK) for t in dict.fromkeys(x for x in looks if x)]
        jobs += [(t, SYSTEM) for t in dict.fromkeys(x for x in texts if x) if t not in dict(jobs)]
        if not jobs or not self.cfg.get("translate", True):
            return {}
        out: dict[str, str] = {}
        loaded_here = False
        try:
            if IDENT not in (self._lms("ps").stdout or ""):
                loaded_here = True  # set first: a load that fails halfway still gets unloaded
                self._lms("load", self.cfg["translate_model"], "--identifier", IDENT, "-c", "4096", "-y")
            for t, system in jobs:
                body = {"model": IDENT, "temperature": 0.2, "max_tokens": 200, "reasoning_effort": "none",
                        "messages": [{"role": "system", "content": system}, {"role": "user", "content": t}]}
                en = _clean(self.chat(self.cfg["llm_url"], body))
                if en and not has_thai(en):
                    out[t] = en
        except Exception:  # LM Studio missing, not running, model gone: keep the Thai text
            return {}
        finally:
            if loaded_here:  # give the RAM back before the image model starts
                try:
                    self._lms("unload", IDENT)
                except Exception:
                    pass
        return out
