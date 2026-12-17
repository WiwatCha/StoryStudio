import urllib.error

from studio.translate import Translator, has_thai


def test_has_thai():
    assert has_thai("เธอเดินถือไม้เท้า")
    assert not has_thai("she walks with a staff")
    assert not has_thai("")


class Lms:
    def __init__(self, loaded=""):
        self.calls, self.loaded = [], loaded

    def __call__(self, argv, **kw):
        self.calls.append(argv[1:])
        out = self.loaded if argv[1] == "ps" else ""
        return type("R", (), {"stdout": out, "returncode": 0})()


CFG = {"lms_bin": "/lms", "llm_url": "http://x/v1", "translate_model": "qwen", "translate": True}


def test_translates_all_texts_with_one_load_and_unloads_after():
    lms, asked = Lms(), []

    def chat(url, body):
        asked.append(body["messages"][-1]["content"])
        return '"<think>x</think> She walks."' if "เดิน" in asked[-1] else "A castle."
    t = Translator(CFG, run=lms, chat=chat)
    assert t.translate_many(["เธอเดิน", "ปราสาท"]) == {"เธอเดิน": "She walks", "ปราสาท": "A castle"}  # prompt adds its own "."
    assert [c[0] for c in lms.calls].count("load") == 1
    assert lms.calls[-1][:2] == ["unload", "studio-translate"]


def test_leaves_a_model_it_did_not_load():
    lms = Lms(loaded="studio-translate")
    Translator(CFG, run=lms, chat=lambda u, b: "Hi.").translate_many(["สวัสดี"])
    assert not any(c[0] in ("load", "unload") for c in lms.calls)


def test_failure_returns_nothing_so_caller_keeps_thai():
    def down(url, body):
        raise urllib.error.URLError("refused")
    lms = Lms()
    assert Translator(CFG, run=lms, chat=down).translate_many(["เธอเดิน"]) == {}
    assert lms.calls[-1][0] == "unload"


def test_disabled_or_nothing_to_do_never_touches_lm_studio():
    lms = Lms()
    assert Translator({**CFG, "translate": False}, run=lms, chat=None).translate_many(["เธอเดิน"]) == {}
    assert Translator(CFG, run=lms, chat=None).translate_many([]) == {}
    assert lms.calls == []


def test_character_looks_get_their_own_instructions_in_the_same_load():
    lms, systems = Lms(), {}

    def chat(url, body):
        systems[body["messages"][-1]["content"]] = body["messages"][0]["content"]
        return "x"
    out = Translator(CFG, run=lms, chat=chat).translate_many(["เธอเดิน"], looks=["ชายผมเงิน"])
    assert set(out) == {"เธอเดิน", "ชายผมเงิน"}
    assert [c[0] for c in lms.calls].count("load") == 1
    assert "she" in systems["เธอเดิน"].lower()
    assert "she" not in systems["ชายผมเงิน"].lower() and "appearance" in systems["ชายผมเงิน"].lower()
