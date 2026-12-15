#!/usr/bin/env python3
"""
Build Chess Hints into a single standalone Windows .exe.

What a buyer gets: one file, "Chess Hints.exe". No Python, no downloads,
nothing to install, works offline — Stockfish and every library are inside it.

How it's protected: Nuitka *compiles* the Python to machine code (C under the
hood), so there's no readable source and no .pyc bytecode to pull out of the
finished file. That's stronger than obfuscation, and free.

Run this ON A WINDOWS COMPUTER (or let GitHub build it — see BUILDING.md):

    py -3.12 -m pip install -r build/requirements-build.txt
    py -3.12 build/build.py

The finished app lands in   dist/Chess Hints.exe
and a ready-to-sell zip in  dist/ChessHints-Windows.zip

Honest note on "so no one can copy it": no program that runs on someone
else's computer can be made truly uncopyable — a determined, skilled person
can always get *something*. Compiling with Nuitka makes casual copying and
reading the source genuinely hard, which is the realistic goal. Don't promise
buyers it's uncrackable.
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "_app")
BUILD = os.path.join(ROOT, "build")
DIST = os.path.join(ROOT, "dist")
WORK = os.path.join(BUILD, "_work")
ENTRY = os.path.join(APP, "Overlay_Hint.pyw")
STOCKFISH = os.path.join(APP, "stockfish.exe")
ICON = os.path.join(APP, "chesshints.ico")
NAME = "Chess Hints"
VERSION = "1.0.0"


def run(cmd):
    print("\n>", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def main():
    if os.name != "nt":
        print("! This produces a WINDOWS .exe and is meant to run on Windows.")
        print("  On Mac/Linux, push to GitHub and let the Actions build run (see BUILDING.md).")
    if not os.path.isfile(STOCKFISH):
        # The engine isn't kept in the repo (too big); fetch it once.
        print("stockfish.exe not found — downloading it…")
        subprocess.run([sys.executable, os.path.join(BUILD, "fetch_stockfish.py")], check=True)
    if not os.path.isfile(STOCKFISH):
        sys.exit("Still can't find _app/stockfish.exe after download.")

    if not os.path.isfile(ICON):
        print("Drawing the app icon…")
        subprocess.run([sys.executable, os.path.join(BUILD, "make_icon.py")], check=False)

    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(DIST, exist_ok=True)

    cmd = [
        sys.executable, "-m", "nuitka",
        "--onefile",                       # one .exe
        "--standalone",
        "--assume-yes-for-downloads",      # let Nuitka fetch its compiler/deps unattended
        "--enable-plugin=tk-inter",        # bundle Tcl/Tk so tkinter works
        "--include-package=PIL",           # Pillow (screen reading)
        # pyttsx3 loads its Windows voice driver dynamically; name the pieces
        # so "read hints aloud" works in the built app.
        "--include-module=pyttsx3.drivers",
        "--include-module=pyttsx3.drivers.sapi5",
        "--include-package=comtypes",
        "--include-data-files=%s=stockfish.exe" % STOCKFISH,
        "--output-filename=%s.exe" % NAME,
        "--output-dir=" + WORK,
        "--company-name=Chess Hints",
        "--product-name=Chess Hints",
        "--file-version=" + VERSION,
        "--product-version=" + VERSION,
        "--file-description=Chess Hints - accessible move helper",
        "--windows-console-mode=disable",  # no black console window
    ]
    if os.path.isfile(ICON):
        cmd.append("--windows-icon-from-ico=" + ICON)
    cmd.append(ENTRY)
    run(cmd)

    built = os.path.join(WORK, NAME + ".exe")
    if not os.path.isfile(built):
        # on non-Windows Nuitka names it without .exe
        alt = os.path.join(WORK, NAME + ".bin")
        built = alt if os.path.isfile(alt) else os.path.join(WORK, NAME)
    final = os.path.join(DIST, NAME + ".exe")
    shutil.copy(built, final)
    print("\nBuilt:", final)

    # Zip it with the buyer-facing readme and the Stockfish license.
    stage = os.path.join(WORK, "ChessHints-Windows")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage, exist_ok=True)
    shutil.copy(final, stage)
    for extra in ("README.txt", "Stockfish_LICENSE.txt"):
        for folder in (ROOT, APP):
            src = os.path.join(folder, extra)
            if os.path.isfile(src):
                shutil.copy(src, stage)
                break
    shutil.make_archive(os.path.join(DIST, "ChessHints-Windows"), "zip", stage)
    print("Zipped:", os.path.join(DIST, "ChessHints-Windows.zip"))
    print("\nDone. Test 'dist/Chess Hints.exe' on a real Windows PC before selling.")


if __name__ == "__main__":
    main()
