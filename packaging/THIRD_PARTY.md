# Third-party software in Story Studio.app

Story Studio is a personal project. Its own code: all rights reserved.
The models it can download are not part of the app; each comes from its owner under its own licence
(listed in the app: ⓘ → ใบอนุญาต / Licences).

The app bundles these programs, unchanged:

| Program | Where in the app | Licence | Source |
|---|---|---|---|
| FFmpeg 9.0 (static arm64 build from imageio-ffmpeg, built with libx264, `--enable-gpl`) | Contents/Resources/bin/ffmpeg | GPL-2.0-or-later (text: GPL-2.0.txt) | Source of this build: https://ffmpeg.org/releases/ (FFmpeg 9.0) and the build scripts at https://github.com/imageio/imageio-binaries ; x264: https://code.videolan.org/videolan/x264 |
| CPython 3.12 (python-build-standalone) | Contents/Resources/python | PSF-2.0 and the licences of its parts (text: Python-LICENSE.txt) | https://github.com/astral-sh/python-build-standalone |
| uv | Contents/Resources/bin/uv | MIT or Apache-2.0 | https://github.com/astral-sh/uv |
| FastAPI, Starlette, Pydantic, Uvicorn, AnyIO, h11, click, python-multipart | Contents/Resources/site | MIT / BSD-3-Clause / Apache-2.0 | https://pypi.org |
| psutil | Contents/Resources/site | BSD-3-Clause | https://github.com/giampaolo/psutil |
| NumPy | Contents/Resources/site | BSD-3-Clause (+ bundled parts, see its dist-info) | https://numpy.org |
| OpenCV (opencv-python-headless) | Contents/Resources/site | Apache-2.0 (+ bundled parts, see its dist-info) | https://github.com/opencv/opencv-python |
| React, React DOM, Vite (built into the web page) | Contents/Resources/app/frontend | MIT | https://github.com/facebook/react |

Each Python package's own licence file is kept in its `*.dist-info` folder under Contents/Resources/site.
To get the FFmpeg source for this exact build, see the links above, or ask the maker of this copy.

Model runtimes that the app sets up on first run (mflux, ltx-2-mlx, mlx-audio, MLX) are MIT-licensed and are
installed by uv from their official sources; they are not inside the .dmg.
