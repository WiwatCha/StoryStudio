import pytest
from studio.validate import check_size, check_frames


def test_size_multiple_of_32_ok():
    check_size(1024, 576)


@pytest.mark.parametrize("w,h", [(1000, 576), (1024, 570), (0, 576), (-32, 64)])
def test_size_rejects_non_multiple_or_nonpositive(w, h):
    with pytest.raises(ValueError):
        check_size(w, h)


@pytest.mark.parametrize("n", [9, 25, 49, 97])
def test_frames_8k_plus_1_ok(n):
    check_frames(n)


@pytest.mark.parametrize("n", [96, 98, 1, 0])
def test_frames_rejects_other(n):
    with pytest.raises(ValueError):
        check_frames(n)
