#!/usr/bin/env python3
"""
Fetch the Stockfish chess engine for the Windows build.

The engine is ~100 MB, too big to keep in the repo, so the build downloads it
from Stockfish's official GitHub release instead. Pinned to the release the app
was tested with. Stockfish 19 ships a "universal" Windows binary that detects
the CPU at runtime, so one file runs on old and new machines alike.

Writes the engine to _app/stockfish.exe. Run on a machine with internet (the
GitHub build runner, or your own PC). Safe to re-run: it skips the download if
the file is already there.

    python build/fetch_stockfish.py
"""
import io
import json
import os
import ssl
import sys
import urllib.request
import zipfile

TAG = "sf_19"                       # the Stockfish release this app was tested with
REPO = "official-stockfish/Stockfish"
APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_app")
TARGET = os.path.join(APP, "stockfish.exe")


def _get(url, token):
    req = urllib.request.Request(url, headers={"User-Agent": "chess-hints-build"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    return urllib.request.urlopen(req, timeout=120, context=ssl.create_default_context())


def main():
    if os.path.isfile(TARGET) and os.path.getsize(TARGET) > 1_000_000:
        print("stockfish.exe already present — skipping download.")
        return
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

    # Find the Windows .zip asset on the pinned release.
    api = "https://api.github.com/repos/%s/releases/tags/%s" % (REPO, TAG)
    print("Looking up", TAG, "on", REPO, "…")
    data = json.load(_get(api, token))
    assets = data.get("assets", [])
    names = [a["name"] for a in assets]
    win_zips = [a for a in assets
                if "windows" in a["name"].lower() and a["name"].lower().endswith(".zip")]
    if not win_zips:
        sys.exit("No Windows .zip asset found on %s. Assets were: %s" % (TAG, names))
    # Prefer a plain x86-64 universal build; otherwise take the first Windows zip.
    win_zips.sort(key=lambda a: ("avx512" in a["name"].lower(), "bmi2" in a["name"].lower(),
                                 "avx2" in a["name"].lower(), len(a["name"])))
    asset = win_zips[0]
    print("Downloading", asset["name"], "…")
    blob = _get(asset["browser_download_url"], token).read()

    # Pull the .exe out of the zip (it sits in a 'stockfish/' subfolder).
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        exe = max((n for n in z.namelist() if n.lower().endswith(".exe")),
                  key=lambda n: z.getinfo(n).file_size, default=None)
        if not exe:
            sys.exit("The downloaded zip had no .exe inside: %s" % z.namelist())
        os.makedirs(APP, exist_ok=True)
        with z.open(exe) as src, open(TARGET, "wb") as out:
            out.write(src.read())
    print("Wrote", TARGET, "(%.0f MB)" % (os.path.getsize(TARGET) / 1048576))


if __name__ == "__main__":
    main()
