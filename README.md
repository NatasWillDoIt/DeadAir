# DeadAir

Cut the dead air out of a video and edit it into shorts.

DeadAir finds the quiet parts of a video and keeps the loud parts, with a little room around each one. It cuts picture and sound together, crops to the shape you pick, adds a style, and saves one short video.

## How to use it

<video controls width="100%" src="docs/deadair-howto.mp4"></video>

[Watch or download the how-to video](docs/deadair-howto.mp4) (54 s, 1080p, no sound).

1. Start DeadAir: double-click `start.bat` on Windows, or run `./start.sh` on Linux or macOS. The app opens in your browser.
2. Add a video: drop in a file, or paste a link.
3. Pick a style and a shape.
4. Press **Make my shorts**.
5. Find the finished video in the **My Shorts** folder.

### Blood web page

The Blood version has a small local web page:

```sh
cd blood
./start.sh --web
```

Open `http://127.0.0.1:8765`, drop in a file, pick a shape and a style, then press **Cut the dead air**. The page listens on `127.0.0.1` only and does one cut at a time.

## What is in this repo

- `app.py`, `engine/`, `static/` – the Python desktop app (captions, best moments, link downloads).
- `blood/` – the Blood version of DeadAir (Blood 0.0.29): the `bdead` command line and the local web page. See [blood/README.txt](blood/README.txt).
- `README.txt` – setup notes for the desktop app.
- `docs/deadair-howto.mp4` – the how-to video.

The cut logic for the Blood version lives in its own repo: [NatasWillDoIt/deadair-core](https://github.com/NatasWillDoIt/deadair-core) (tag `v0.1.0`).

## Requirements

- Python 3.10 to 3.14, or Blood 0.0.29 with Clang 16 or newer for the Blood version.
- ffmpeg on `PATH`, or `DEADAIR_FFMPEG` set to the full path of ffmpeg.
- The start scripts install the Python packages the first time you run them.

## Links

- Website: [natasdacreator.dev](https://natasdacreator.dev)
- How-to video: [docs/deadair-howto.mp4](docs/deadair-howto.mp4)
- Blood version notes: [blood/README.txt](blood/README.txt)
- Core library: [NatasWillDoIt/deadair-core](https://github.com/NatasWillDoIt/deadair-core)
