from studio.progress import parse, peak_gb


def test_parse_mflux_tqdm():
    assert parse(" 44%|████▍     | 4/9 [00:56<01:09, 13.95s/it]") == (4, 9)


def test_parse_ltx_denoising():
    assert parse("Denoising:  25%|██▌       | 2/8 [00:15<00:47,  7.97s/it]") == (2, 8)


def test_parse_ignores_plain_text():
    assert parse("hello") is None
    assert parse("[Encoding prompt] done in 8.5s") is None


def test_parse_ignores_file_fetch_bars():
    assert parse("Fetching 13 files: 100%|██████████| 13/13 [00:00<00:00]") is None


def test_peak_gb_takes_max():
    text = "Peak MLX memory: 4.49 GB\n[vae-decode tiling] peak Metal memory 14.02 GB\n"
    assert peak_gb(text) == 14.02


def test_peak_gb_none():
    assert peak_gb("nothing") is None
