import pytest
from studio.prompts import (LIGHTING, SIZES, STYLE, backlight_warning, hero_prompt, select_refs,
                            shot_prompt, view_prompt)

SHEET = {"hero": "/h.png", "threeq": "/t.png", "side": "/s.png", "full": "/f.png", "back": "/b.png"}


def test_close_up_uses_hero_then_threeq():
    assert select_refs("close", SHEET) == ["/h.png", "/t.png"]


def test_back_uses_hero_back_full():
    assert select_refs("back", SHEET) == ["/h.png", "/b.png", "/f.png"]


@pytest.mark.parametrize("size", ["medium", "wide"])
def test_other_sizes_use_hero_full(size):
    assert select_refs(size, SHEET) == ["/h.png", "/f.png"]


def test_unknown_size_rejected():
    with pytest.raises(ValueError):
        select_refs("huge", SHEET)


@pytest.mark.parametrize("text", ["เดินย้อนแสงตอนเย็น", "Backlit by the sun", "the sun behind her"])
def test_backlight_warning_true(text):
    assert backlight_warning(text)


def test_backlight_warning_false():
    assert not backlight_warning("นั่งอ่านหนังสือในร้านกาแฟ")


def test_shot_prompt_identity_before_description_and_no_text():
    shot = {"size": "close", "description": "ยิ้มให้กล้อง", "lighting": "night_city", "extra": ""}
    p = shot_prompt(shot, "Nara, a young woman with two hair buns", "real")
    assert p.index("Nara") < p.index("ยิ้มให้กล้อง")
    assert "close-up" in p and LIGHTING["night_city"][1] in p and STYLE["real"] in p
    assert p.rstrip().endswith("No text.")


def test_shot_prompt_appends_extra_instruction():
    shot = {"size": "wide", "description": "d", "lighting": "soft_day", "extra": "ถือร่มสีแดง"}
    assert "ถือร่มสีแดง" in shot_prompt(shot, "id", "anime")


def test_back_view_prompt_mentions_behind_and_plain_back():
    p = view_prompt("back", "anime")
    assert "behind" in p and "plain back" in p


def test_hero_prompt_is_front_portrait():
    p = hero_prompt("หญิงสาวผมดำมัดจุก", "real")
    assert p.startswith("หญิงสาวผมดำมัดจุก") and "Front-facing" in p


def test_all_sizes_have_thai_labels():
    assert {k: v[0] for k, v in SIZES.items()} == {"close": "ใกล้", "medium": "กลาง", "wide": "ไกล", "back": "ด้านหลัง"}


def test_view_prompt_starts_with_identity_when_given():
    p = view_prompt("full", "real", "หญิงสาวใส่คาร์ดิแกนสีครีม")
    assert p.startswith("หญิงสาวใส่คาร์ดิแกนสีครีม") and "full body" in p


def test_view_prompt_without_identity_unchanged():
    assert view_prompt("side", "anime", "").startswith("The same person")


def test_shot_prompt_uses_cached_english_for_thai_text():
    from studio.prompts import shot_prompt
    s = {"size": "wide", "lighting": "soft_day", "description": "เธอเดิน", "extra": "ยิ้ม",
         "en": {"เธอเดิน": "she walks", "ยิ้ม": "smiling"}}
    p = shot_prompt(s, "girl", "anime")
    assert "she walks" in p and "smiling" in p and "เธอ" not in p
    assert "เธอเดิน" in shot_prompt({**s, "en": {}}, "girl", "anime")


def test_shot_prompt_has_no_double_full_stop():
    s = {"size": "wide", "description": "x", "en": {"x": "she walks."}, "lighting": "soft_day", "extra": ""}
    from studio import prompts
    assert ".." not in prompts.shot_prompt(s, "Asian female.", "real")


def test_close_up_keeps_whole_head_in_frame():
    # 2026-12-19 test: a tight crop cut off forehead and chin and the face drifted; asking for the whole head fixed it
    p = shot_prompt({"size": "close", "description": "d", "lighting": "window", "extra": ""}, "id", "real")
    assert "whole head in frame" in p and "forehead, chin" in p
    assert "whole head" not in shot_prompt({"size": "medium", "description": "d", "lighting": "window"}, "id", "real")
