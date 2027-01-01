DEADAIR (BLOOD) - cut the dead air out of a video

This is the Blood version of DeadAir. It removes quiet parts from a video and
saves one shorter video. It is a work in progress.

The reusable pieces live in their own repo:
  https://github.com/NatasWillDoIt/deadair-core  (Blood package deadair_core, tag v0.1.0)
This app depends on that library. package.lock pins the exact commits.

WHAT THE LIBRARY DOES (deadair_core)
  - Finds loud and quiet 50 ms steps in the sound.
  - Plans the kept ranges and caps the total length.
  - Gives the output size for a shape and the ffmpeg filters for a style.
  - Gives a unique temp sound name and runs ffmpeg.

WHAT THIS APP DOES
  1. Reads the sound with ffmpeg.
  2. Finds the quiet parts and keeps the loud parts, with 0.10 s room before
     and 0.18 s after.
  3. Cuts the video and sound together, applies the shape and style, and
     saves the result in "My Shorts".
  4. Has a small local web page: drop in a file, pick a shape and a style,
     and press "Cut the dead air".

WHAT IT DOES NOT DO YET
  - No captions. Speech-to-text (Whisper) is not in Blood yet.
  - No zoom or moving effects. Styles are color and light filters only.
  - No "best moments" picking. It cuts all dead air, up to --max-len seconds.
  - No links, no YouTube or Discord.
  - The web page has no sign-in: it listens on 127.0.0.1 only, for this computer.
  - One cut at a time. The page waits until the cut is finished.

NEEDS
  - Blood 0.0.29 and Clang 16 or newer.
    Linux/macOS:
      curl -fsSL https://raw.githubusercontent.com/anomalyco/blood/HEAD/tools/install/install.sh | sh
      sudo apt install clang lld        (or your system's package manager)
    Windows 10/11:
      powershell -File https://raw.githubusercontent.com/anomalyco/blood/HEAD/tools/install/install.ps1
      Blood on Windows also needs Clang 16+, lld-link, MSVC Build Tools and
      the Windows SDK. You may need a "Developer Command Prompt".
  - ffmpeg: put "ffmpeg" on PATH, or set DEADAIR_FFMPEG to the full path of
    ffmpeg.exe / ffmpeg.
  - Internet on the first build, to get deadair_core and the http library
    from GitHub.

HOW TO RUN
  Web page (Linux/macOS):
    ./start.sh --web
    then open http://127.0.0.1:8765 in your browser
  Web page (Windows):
    start.bat --web
    then open http://127.0.0.1:8765 in your browser
    (or make a shortcut to start.bat with --web added)
  Keep the window open while you use the page. Press Ctrl+C to stop.

  Command line (Linux/macOS):
    ./start.sh video.mp4
    ./start.sh video.mp4 --shape 1:1 --style noir --out "My Shorts"
  Command line (Windows):
    start.bat video.mp4
    or drag the video file onto start.bat

  start.sh gets the libraries and builds ./bdead when it is missing or older
  than the source. Run it from the blood folder (it moves there itself).

WEB PAGE
  - GET  /                 the page (static/index.html)
  - POST /api/cut?name=..&shape=..&style=..
                           the body is the video file; answers JSON
                           {"ok", "message", "short"}
  - GET  /api/short?name=.. the finished short as video/mp4
  Uploads are saved as work/upload_<pid>_<time>.<ext> and removed after the cut.
  Names are cleaned, so the page cannot read files outside "My Shorts".

OPTIONS
  <video>          The video file to edit.
  --shape NAME     9:16 (default, 1080x1920), 1:1 (1080x1080), 16:9 (1920x1080).
  --style NAME     hype (default), clean, cinematic, arcade, retro, comic,
                   noir, dream, spotlight, horror.
  --gap SECONDS    Shortest pause that gets cut. Default 0.45.
  --max-len SEC    Longest length of the result. Default 45.
  --out DIR        Where to save the result. Default "My Shorts".
  --web            Start the local web page on port 8765.

TESTS
  blood test --engine vm     (or: blood test)
  blood check
  blood build

FILES
  main.blood          The app: command line, cut and save.
  web.blood           The local web server and its handlers.
  util.blood          Name, extension and query helpers, with tests.
  package.blood       Package name, entry point and dependencies (deadair_core, http).
  package.lock        Pinned deadair_core and http commits.
  static/index.html   The small web page.
  start.sh            Build and run on Linux/macOS.
  start.bat           Build and run on Windows.
  README.txt          This file.

DEVELOPMENT NOTES
  - The temp sound file is "deadair_sound_<pid>_<time>.raw" in the output
    folder. A defer removes it when the run ends, also on errors.
  - To use a newer deadair_core: change the tag in package.blood, then run
    blood pkg lock.
  - Tested on Linux with Blood 0.0.29 and Clang 18. start.bat has not been
    run on Windows yet. The web page was tested with curl, not in a browser.
