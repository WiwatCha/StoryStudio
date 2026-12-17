import pytest
from studio.engines import build

CFG = {"zimage_bin": "/z", "flux2_bin": "/f", "ltx_bin": "/l",
       "zimage_model": "/zm", "flux2_model": "/fm", "ltx_model": "/lm"}


def test_zimage_argv():
    job = {"engine": "zimage", "prompt": "p", "seed": 7, "width": 1024, "height": 1024, "output": "/o.png"}
    assert build(job, CFG) == ["/z", "--model", "/zm", "--width", "1024", "--height", "1024",
                               "--steps", "9", "--seed", "7", "--prompt", "p", "--output", "/o.png"]


def test_flux2_argv_with_refs_in_order():
    job = {"engine": "flux2", "prompt": "p", "seed": 301, "width": 1024, "height": 576,
           "refs": ["/a.png", "/b.png"], "output": "/o.png"}
    assert build(job, CFG) == ["/f", "--model", "/fm", "--image-paths", "/a.png", "/b.png",
                               "--width", "1024", "--height", "576", "--seed", "301",
                               "--prompt", "p", "--output", "/o.png"]


def test_ltx_argv_always_low_ram():
    job = {"engine": "ltx", "prompt": "p", "seed": 501, "width": 768, "height": 448, "frames": 97,
           "image": "/k.png", "output": "/v.mp4"}
    assert build(job, CFG) == ["/l", "generate", "--distilled", "--model", "/lm", "-f", "97",
                               "--frame-rate", "24", "-W", "768", "-H", "448", "--seed", "501",
                               "--image", "/k.png", "0", "1.0", "--low-ram", "--prompt", "p", "-o", "/v.mp4"]


def test_bad_size_rejected():
    with pytest.raises(ValueError):
        build({"engine": "flux2", "prompt": "p", "seed": 1, "width": 1000, "height": 576,
               "refs": ["/a"], "output": "/o"}, CFG)


def test_bad_frames_rejected():
    with pytest.raises(ValueError):
        build({"engine": "ltx", "prompt": "p", "seed": 1, "width": 768, "height": 448, "frames": 96,
               "image": "/k", "output": "/o"}, CFG)


def test_flux2_needs_refs():
    with pytest.raises(ValueError):
        build({"engine": "flux2", "prompt": "p", "seed": 1, "width": 1024, "height": 576,
               "refs": [], "output": "/o"}, CFG)


CFG3 = {**CFG, "flux3_bin": "/f3", "flux3_model": "/f3m"}


def test_flux3_argv_with_refs_in_order():
    job = {"engine": "flux3", "prompt": "p", "seed": 301, "width": 1024, "height": 576,
           "refs": ["/a.png", "/b.png"], "output": "/o.png"}
    assert build(job, CFG3) == ["/f3", "--model", "/f3m", "--image-paths", "/a.png", "/b.png",
                                "--width", "1024", "--height", "576", "--seed", "301",
                                "--prompt", "p", "--output", "/o.png"]


def test_flux3_float16_only_when_configured():
    job = {"engine": "flux3", "prompt": "p", "seed": 1, "width": 1024, "height": 576,
           "refs": ["/a.png"], "output": "/o.png"}
    argv = build(job, {**CFG3, "flux3_float16": True})
    assert argv[argv.index("--compute-precision") + 1] == "float16"
    assert "--compute-precision" not in build(job, CFG3)


def test_flux3_needs_refs():
    with pytest.raises(ValueError):
        build({"engine": "flux3", "prompt": "p", "seed": 1, "width": 1024, "height": 576,
               "refs": [], "output": "/o.png"}, CFG3)
