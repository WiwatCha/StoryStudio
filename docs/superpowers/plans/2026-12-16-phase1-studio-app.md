# Story Studio Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local browser app where a non-technical user creates a consistent character (hero + 4-view sheet, locked) and a 6-shot storyboard of keyframes, with no Terminal.

**Architecture:** FastAPI backend (own uv venv, Python 3.11) runs the existing MLX CLIs as subprocesses through a disk-persisted serial job queue, one model process at a time, and pushes queue/progress/RAM state over a WebSocket. Pure logic (validators, command builders, ref selection, prompts, progress parsing) is unit-tested with pytest. A React + Vite + TypeScript frontend (Thai UI) is built to `frontend/dist` and served by FastAPI.

**Tech Stack:** Python 3.11, uv, FastAPI, uvicorn, psutil, pytest; Node 26, React 18, Vite, TypeScript.

**Spec:** Coordinator brief of 2026-12-16 (Phase 1), recipes in `~/Downloads/StoryStudio-Phase0/phase0.sh` and `phase0_r2.sh`.

## Global Constraints

- App folder `~/Downloads/StoryStudio-App` only; other folders are read-only (models, Phase 0 scripts).
- Never install into the model venvs; backend has its own uv venv.
- Exactly one model process at a time.
- Width/height multiples of 32; LTX frames 8k+1; LTX always `--low-ram` (skill rule 2).
- Engine CLIs: `mflux-generate-z-image-turbo`, `mflux-generate-flux2-edit` in `~/Downloads/ECHOES of LUMEN Asset (M1)/zimg-env/bin`; `ltx-2-mlx` in `~/Downloads/MLX-VIDEO/ltx-2-mlx/.venv/bin`. Model dirs `~/Downloads/Z-Image Turbo`, `~/Downloads/FLUX2-Klein-4B`, `~/Downloads/MLX-VIDEO/ltx-2.3-mlx-q4`. All in `config.json`, first-run defaults to these.
- Every output gets a sidecar `<name>.json`: engine, full argv, prompt, seed, refs, width, height, seconds, peak memory GB.
- Data under `studio_data/{characters,projects}/<id>/` as JSON + images.
- UI text in Thai, one main button per screen, advanced settings under "ปรับละเอียด".
- Sizes: hero portrait 1024x1024 (Z-Image, 9 steps); sheet views 768x1024; keyframes 1024x576.
- ETA defaults: zimage 130 s, flux2 120 s, ltx 190 s; replaced by measured averages.
- Commit after each task.

## Review Focus

1. Backend restarts while a job is running → that job goes back to queued and reruns; no duplicate process.
2. Cancel the running job → the model process (and its children) is killed, RAM returns, the next job starts.
3. Back view queued before the full-body view has finished or after it failed → back job fails with a clear Thai message, does not run with a missing ref.
4. User writes ย้อนแสง / backlit in a shot → visible warning, generation still allowed.
5. Re-roll one sheet view after locking → refused (locked characters are read-only) with a clear message.

---

### Task 1: Scaffold + config + validators

**Files:** Create `backend/pyproject.toml`, `backend/studio/__init__.py`, `backend/studio/config.py`, `backend/studio/validate.py`, `backend/tests/test_validate.py`, `backend/tests/test_config.py`, `.gitignore` (studio_data/, frontend/node_modules, frontend/dist, .venv, config.json).

**Interfaces — Produces:**
- `validate.check_size(w: int, h: int) -> None` raises `ValueError` (Thai message) unless both are positive multiples of 32.
- `validate.check_frames(n: int) -> None` raises unless `n % 8 == 1 and n >= 9`.
- `config.load(path: Path) -> dict` writes defaults on first run; keys `zimage_bin, flux2_bin, ltx_bin, zimage_model, flux2_model, ltx_model, data_dir, port (8765)`.

- [ ] Tests: `check_size(1024,576)` ok; `check_size(1000,576)` raises; `check_frames(97)` ok, `check_frames(96)` raises; `load(tmp)` creates file with default `port == 8765` and returns the same dict on second load.
- [ ] Run, see fail; implement; run, see pass; commit.

### Task 2: Engine command builders + progress parser

**Files:** `backend/studio/engines.py`, `backend/studio/progress.py`, tests.

**Interfaces — Produces:**
- `engines.build(job: dict, cfg: dict) -> list[str]` for `job["engine"] in {"zimage","flux2","ltx"}`; job keys `prompt, seed, width, height, output, refs (list[str]), frames, image`. zimage: `--model --width --height --steps 9 --seed --prompt --output`; flux2: `--model --image-paths *refs --width --height --seed --prompt --output`; ltx: `generate --distilled --model -f --frame-rate 24 -W -H --seed --image IMG 0 1.0 --low-ram --prompt -o`. Calls validators.
- `progress.parse(line: str) -> tuple[int,int] | None` from tqdm `N/M` (`" 44%|████▍     | 4/9 [..."`, `"Denoising:  25%|..| 2/8 ["`).
- `progress.peak_gb(text: str) -> float | None` from `"Peak MLX memory: 4.49 GB"` or `"peak Metal memory 14.02 GB"` (max of matches).

- [ ] Tests pin each argv exactly (flags from `--help`), invalid size raises, ltx contains `--low-ram`, parse examples above, `parse("hello") is None`, `peak_gb` max of two lines.
- [ ] fail → implement → pass → commit.

### Task 3: Prompts + reference selection + lighting

**Files:** `backend/studio/prompts.py`, tests.

**Interfaces — Produces:**
- `STYLE = {"real": "...35mm film still...", "anime": "Japanese anime key visual..."}` (texts from phase0.sh).
- `hero_prompt(desc: str, style: str) -> str`; `view_prompt(view: str, style: str) -> str` for `threeq, side, full, back` (back adds "hairstyle clearly visible from behind exactly as in the reference, plain back of the outfit"); `shot_prompt(shot: dict, identity: str, style: str) -> str` = "The same person from the reference images with identical face, hairstyle and outfit." + identity + size phrase + description + lighting text + extra + style + "No text."
- `SIZES = {"close": "close-up", "medium": "medium shot", "wide": "wide shot", "back": "seen from behind, over-the-shoulder"}` with Thai labels ใกล้/กลาง/ไกล/ด้านหลัง.
- `LIGHTING`: dict key → (Thai label, prompt text), all lighting the face from the front or side.
- `select_refs(size: str, sheet: dict[str,str]) -> list[str]`: close → [hero, threeq]; back → [hero, back, full]; else [hero, full].
- `backlight_warning(text: str) -> bool` true for ย้อนแสง, backlit, "sun behind".

- [ ] Tests: each select_refs case; warning true/false; shot_prompt contains identity first and "No text."; view_prompt("back") mentions "behind".
- [ ] fail → implement → pass → commit.

### Task 4: Persistent serial job queue

**Files:** `backend/studio/jobs.py`, `backend/tests/test_jobs.py`, `backend/tests/fake_engine.py` (prints tqdm lines, writes output file, sleeps).

**Interfaces — Produces:** `class JobQueue(path: Path, runner_argv: Callable[[dict], list[str]], on_done: Callable[[dict], None])` with `submit(job: dict) -> dict` (adds `id, status="queued", created`), `cancel(id) -> bool`, `snapshot() -> dict` (`jobs`, `current`, `eta_s`, averages), `start()` worker thread, `stop()`. Persists to `jobs.json` on every change; on load, `running` → `queued`. Runs one subprocess at a time with `start_new_session=True`; cancel kills the process group. Reads merged stdout/stderr, updates `progress`, records `seconds`, `peak_gb` (max of psutil RSS of process tree and `progress.peak_gb`), writes sidecar JSON next to output, status `done|failed|cancelled`, error tail on failure. Pre-run check: every ref exists else `failed` with "ภาพอ้างอิงยังไม่พร้อม". ETA = remaining fraction of current + per-engine averages of queued.

- [ ] Tests (fake engine): two jobs run serially (never overlap, checked by timestamps); progress reaches (3,3); sidecar written with argv/seed; cancel sets cancelled and process gone; reload marks running as queued; missing ref → failed.
- [ ] fail → implement → pass → commit.

### Task 5: Store + API + WebSocket

**Files:** `backend/studio/store.py`, `backend/studio/app.py`, `backend/tests/test_api.py`.

**Interfaces — Produces (REST, JSON):**
- `POST /api/characters` {name, style, description} → character; `POST /api/characters/{id}/refs` (multipart, 1-3 images; first becomes hero); `POST /api/characters/{id}/hero` {count} queues Z-Image candidates; `PUT /api/characters/{id}/hero` {path} picks; `POST /api/characters/{id}/sheet` queues threeq, side, full, back (in that order); `POST /api/characters/{id}/views/{view}/reroll`; `POST /api/characters/{id}/lock`; `GET /api/characters[/{id}]`.
- `POST /api/projects` {name, style}; `PUT /api/projects/{id}/shots` [shots]; `POST /api/projects/{id}/generate` {count} queues count keyframes per shot without a chosen image; `POST /api/projects/{id}/shots/{sid}/reroll` {extra?}; `PUT /api/projects/{id}/shots/{sid}/pick` {path}; `GET /api/projects[/{id}]`.
- `GET /api/meta` (sizes, lighting, styles), `DELETE /api/jobs/{id}`, `GET /files/...` static data, `WS /ws` pushes `{queue: snapshot, ram: {used_gb,total_gb}}` every 1 s.
- Character JSON: `id, name, style, description, hero, hero_candidates[], views{view: path}, view_seeds{}, refs[], locked, identity`. Shot: `id, character_id, size, description, lighting, extra, candidates[], chosen, warning`.
- `on_done(job)` appends output to the target named in `job["target"]` (`{"kind": "hero"|"view"|"shot", ...}`).
- Locked character: reroll/sheet/hero return 409 "ตัวละครถูกล็อกแล้ว".

- [ ] Tests with TestClient and a fake runner: create character → hero queue makes N jobs; lock then reroll → 409; shots PUT with ย้อนแสง → warning true; generate queues 6×count jobs with refs from select_refs.
- [ ] fail → implement → pass → commit.

### Task 6: Frontend (Thai)

**Files:** `frontend/` (Vite React TS): `src/App.tsx` (tabs 👤 ตัวละคร / 🖼 สตอรีบอร์ด), `src/api.ts`, `src/CharacterPage.tsx`, `src/StoryboardPage.tsx`, `src/QueueBar.tsx`, `src/styles.css`.

- Character page: list + create form (ชื่อ, สไตล์ เหมือนจริง|อนิเมะ, วางรูป 1-3 รูป หรือ พิมพ์คำบรรยาย); one main button per step: "สร้างหน้าตัวละคร" → pick → "สร้างชุดต้นแบบ" → per-view "สุ่มใหม่" → "ล็อกตัวละคร". ปรับละเอียด: number of candidates, seed.
- Storyboard: project + shot cards (ตัวละคร, ขนาดช็อต, คำบรรยาย, แสง; warning badge), "สร้างทุกช็อต", tap to pick, สุ่มใหม่, แก้ด้วยคำพูด. ปรับละเอียด: keyframes per shot (default 4).
- QueueBar: current job label + progress bar, ETA, queued count, RAM gauge, ยกเลิก.
- [ ] `npm run build` passes (tsc); commit.

### Task 7: start.command + acceptance on real models

- [ ] `start.command`: `cd "$(dirname "$0")"`, build frontend if `dist` missing, `caffeinate -ims uv run --project backend uvicorn studio.app:app --port 8765 &`, wait for port, `open http://localhost:8765`.
- [ ] Acceptance through the browser: realistic original character from a Thai description, 2 hero candidates, pick, sheet, lock; 6 shots (all four sizes), 2 keyframes each, pick one each. Record timings, screenshots, commit.
