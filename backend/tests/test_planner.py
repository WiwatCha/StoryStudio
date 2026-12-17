import json

import pytest

from studio import planner

NAMES = ["มายด์", "ต้น"]


def shot(**kw):
    s = {"character": "มายด์", "size": "กลาง", "description": "เธอเดินเข้าร้าน", "en": "she walks into the cafe",
         "lighting": "indoor_warm", "camera": "push", "motion": "She pushes the door open and steps inside.",
         "duration": 4}
    s.update(kw)
    return s


def test_parse_accepts_fenced_json_and_maps_thai_sizes():
    text = "Here you go:\n```json\n" + json.dumps({"shots": [shot(), shot(size="close", character="ต้น")]},
                                                   ensure_ascii=False) + "\n```"
    out = planner.parse(text, NAMES, 2)
    assert [s["size"] for s in out] == ["medium", "close"]
    assert out[1]["character"] == "ต้น"
    assert out[0]["camera"] == "push" and out[0]["duration"] == 4


def test_parse_fills_defaults_and_clamps():
    out = planner.parse(json.dumps([shot(lighting="moonlight", camera="zoom", duration=30)]), NAMES, 1)
    assert out[0]["lighting"] == "soft_day" and out[0]["camera"] == "static" and out[0]["duration"] == 8


def test_parse_rejects_unknown_character():
    with pytest.raises(ValueError):
        planner.parse(json.dumps([shot(character="ใครก็ไม่รู้")]), NAMES, 1)


def test_parse_rejects_wrong_count_and_prose():
    with pytest.raises(ValueError):
        planner.parse(json.dumps([shot()]), NAMES, 3)
    with pytest.raises(ValueError):
        planner.parse("Sorry, I cannot help.", NAMES, 1)


class FakeLms:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(argv[1:])

        class R:
            stdout = ""
        return R()


CFG = {"lms_bin": "lms", "llm_url": "http://x", "translate_model": "m9b"}
REQ = {"idea": "วันหนึ่งในคาเฟ่", "characters": [{"name": "มายด์", "look": "young woman"}], "n": 1, "aspect": "16:9"}


def test_run_retries_once_then_succeeds():
    answers = ["not json", json.dumps([shot()], ensure_ascii=False)]
    lms = FakeLms()
    out = planner.run(CFG, REQ, chat=lambda url, body: answers.pop(0), lms=lms)
    assert len(out) == 1 and answers == []
    assert lms.calls[1][:2] == ["load", "m9b"] and lms.calls[-1][0] == "unload"


def test_run_unloads_even_on_failure():
    lms = FakeLms()
    with pytest.raises(ValueError):
        planner.run(CFG, REQ, chat=lambda url, body: "nope", lms=lms)
    assert lms.calls[-1][0] == "unload"


def test_messages_name_characters_and_count():
    m = planner.messages("ไอเดีย", [{"name": "มายด์", "look": "young woman"}], 3, "9:16")
    text = m[0]["content"] + m[1]["content"]
    assert "มายด์" in text and "3" in text and "vertical" in text


def test_parse_matches_names_loosely_and_single_character():
    out = planner.parse(json.dumps([shot(character=" มายด์ (young woman) ")]), NAMES, 1)
    assert out[0]["character"] == "มายด์"
    assert planner.parse(json.dumps([shot(character="Mind")]), ["มายด์"], 1)[0]["character"] == "มายด์"
    assert planner.parse(json.dumps([shot(character="ต้น")]), ["Ton", "ต้น"], 1)[0]["character"] == "ต้น"


def test_run_unloads_a_leftover_model():
    class Lms(FakeLms):
        def __call__(self, argv, **kw):
            r = super().__call__(argv, **kw)
            r.stdout = "studio-planner  loaded" if argv[1] == "ps" else ""
            return r
    lms = Lms()
    planner.run(CFG, REQ, chat=lambda u, b: json.dumps([shot()], ensure_ascii=False), lms=lms)
    assert lms.calls[-1][0] == "unload"


def test_parse_repairs_trailing_commas_and_smart_quotes():
    text = '[{“character”: “มายด์”, "size": "close", "description": "ยิ้ม", "en": "she smiles",},]'
    assert planner.parse(text, ["มายด์"], 1)[0]["en"] == "she smiles"


def test_redo_asks_for_one_shot_with_context_and_note():
    m = planner.messages("ไอเดีย", [{"name": "มายด์", "look": "x"}], 1, "16:9",
                         redo={"index": 2, "context": ["เข้าร้าน", "นั่งวาด", "แมวมา"], "note": "ให้แมวสีดำ"})
    text = m[0]["content"] + m[1]["content"]
    assert "shot 3" in text.lower() and "แมวสีดำ" in text and "นั่งวาด" in text
    assert "exactly 1" in text
