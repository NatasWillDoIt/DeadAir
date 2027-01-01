# DeadAir

▶ **[Watch the how-to video](

https://github.com/user-attachments/assets/277a4947-54a4-4066-bb67-2187ec281e2f

)** (54 s, 1080p, with background music made in Blood)

Website: **[natasdacreator.dev](https://natasdacreator.dev)**

---

DEADAIR - cuts the dead air out of a video and edits it into shorts

START
  1. Unzip the folder somewhere like Documents (not inside the zip).
  2. Double-click start.bat. The first start installs what it needs and takes a few minutes.
     DeadAir needs 64-bit Python 3.10 to 3.14. Python 3.15 and newer do not work yet.
     If no good Python is found, start.bat downloads and installs Python 3.13 for you
     (no admin needed), then installs all the other packages. The app opens in your browser.
     If that download fails, install Python 3.13 by hand from python.org, delete the
     "venv" folder, and open start.bat again.
  3. Paste a link or drop in a video, pick a style, press "Make my shorts".
  Finished videos are saved in the "My Shorts" folder.

UPDATING FROM AN OLDER COPY
  Close DeadAir, unzip this over the old folder and choose "Replace". Your videos, shorts and sign-ins stay.

YOUTUBE AND DISCORD (the Accounts button)
  - Discord: paste a webhook link. The page shows how to get one.
  - YouTube: the app's owner does a one-time Google setup. The page lists the steps.
  - Until Google has checked your project, YouTube locks uploads made by the app as private, for good.
    Use "Upload it by hand" until then.
  - Sign-ins are kept in the "private" folder on this computer. Never share that folder.

GOOD TO KNOW
  - Everything runs on your own PC. Nothing is uploaded unless you share a clip.
  - The first video with captions downloads a speech model (about 480 MB, once).
  - Captions run on the processor, because the speech library doesn't support AMD cards.
    Saving the video uses the graphics card when it can.
  - From links longer than 8 minutes, it gets the sound first, then only the parts it uses.
  - "Best moments" are picked by energy in the sound, not by understanding what is said.
  - If a site stops working, close and reopen the app. It updates its downloader at each start.
  - YouTube links also need a helper called Deno. Setup tries to install it with pip and
    does not stop if that fails (for example when there is no clang): files and other
    links still work. If YouTube links fail, install Deno from https://deno.com (a single
    program, no clang needed) and open a new terminal so it is on PATH.
  - "work" holds temporary files. Removing a video from the list clears its files.
  - Only post videos you have the right to use.

BLOOD VERSION
  The Blood version of DeadAir is in the "blood" folder. It has a command line
  (bdead) and a small local web page. See blood/README.txt for how to build and
  run it. The cut logic lives in its own repo:
  https://github.com/NatasWillDoIt/deadair-core (tag v0.1.0).
