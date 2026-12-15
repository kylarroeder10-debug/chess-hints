# Building the sell-ready Windows app

This turns the project into **one file, `Chess Hints.exe`**, that a buyer
just double-clicks. No Python, no downloads, nothing to install, works
offline. Stockfish and every library are packed inside it, and the code is
compiled to machine code, so the source can't be read out of it.

You have two ways to build. The first needs no Windows computer.

---

## Option A — let GitHub build it (recommended, free, no Windows needed)

1. Make a free account at <https://github.com> and create a new **private**
   repository (private keeps your code to yourself).
2. Upload this whole `ChessHintForKids` folder to it. Easiest way: install
   **GitHub Desktop**, drag the folder in, and click *Publish*. Keep the
   folder layout exactly as it is (`_app/`, `build/`, `.github/`).
3. On the repo's **Actions** tab, the build runs by itself. When it finishes
   (about 5 minutes), open the run and download **ChessHints-Windows** from
   the *Artifacts* box at the bottom. Inside the zip is `Chess Hints.exe`.
4. To cut a numbered release later: make a tag like `v1.0.0`
   (`git tag v1.0.0 && git push --tags`, or do it on GitHub's Releases page).
   The zip is then attached to that Release automatically.

GitHub gives free accounts a generous amount of build minutes per month —
far more than you'll use.

> Note: the Stockfish engine (~100 MB) is **not** stored in the repo. The
> build downloads it automatically from Stockfish's official GitHub release
> (`build/fetch_stockfish.py`), so the repo stays small and the push is fast.

---

## Option B — build on your own Windows PC

1. Install **Python 3.12** from <https://www.python.org/downloads/> and tick
   *"Add python.exe to PATH"* on the first screen.
2. Open **PowerShell** in the `ChessHintForKids` folder and run:

   ```powershell
   py -3.12 -m pip install -r build/requirements-build.txt
   py -3.12 build/build.py
   ```

3. The app appears at `dist/Chess Hints.exe`, and a ready-to-sell
   `dist/ChessHints-Windows.zip` next to it.

The first compile downloads a C compiler the first time (Nuitka does this
automatically) and can take 5–15 minutes. Later builds are faster.

---

## Before you sell the .exe

- **Test it on a real Windows PC** (ideally Windows 10 *and* 11), including a
  laptop set to 125% or 150% display scaling, and with your chess site open.
  Check that hints, arrows and **Play it for me** all work.
- **First launch warning.** Because the app is new and unsigned, Windows may
  show *"Windows protected your PC"*. Click **More info → Run anyway**. Your
  store FAQ already explains this. To remove the warning entirely you'd buy a
  code-signing certificate (a few hundred dollars a year) — optional for now.
- **Antivirus.** Apps that move the mouse (the *Play it for me* feature) are
  occasionally flagged by mistake. If that happens, submit the `.exe` to
  Microsoft at <https://www.microsoft.com/wdsi/filesubmission> and to any
  antivirus that flags it; they clear it quickly.

## About "encrypting so no one can copy it"

The build uses **Nuitka**, which *compiles* your Python into machine code (C
under the hood). The finished `.exe` contains no `.py` source and no `.pyc`
bytecode to pull out and read — which is stronger protection than obfuscating
bytecode, and it's free.

Be realistic, though: **no app that runs on someone else's computer can be
made truly uncopyable.** Someone determined and skilled can always get
*something* out of a program their own machine runs. Compiling raises the bar
a lot; it isn't a vault. So don't advertise it as uncrackable — just sell the
app on what it does.

## Where the app keeps its files

The built app saves settings and what it has learned about a site's pieces in
`%LOCALAPPDATA%\Chess Hints`, not next to the `.exe`. That's so it works even
if a buyer puts it in a read-only place like Program Files.
