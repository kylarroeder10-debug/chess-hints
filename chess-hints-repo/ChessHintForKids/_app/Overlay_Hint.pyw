#!/usr/bin/env python3
"""
Overlay Hint — watches your chess website on screen and suggests the
top 3 moves, live, with no changes needed to the website itself.

HOW IT WORKS (plain English)
-----------------------------
1. ONE-TIME SETUP: you tell it where the board is on your screen by
   clicking its top-left and bottom-right corners, while the board is
   showing the normal starting position.
2. From then on, it quietly takes a peek at that part of the screen
   every second or so. When it notices squares have changed (the bot
   moved, or you moved), it figures out what move just happened and
   keeps its own internal "copy" of the game perfectly in sync.
3. Whenever it's your turn, it works out the best 3 moves and shows
   them in a small floating panel, and highlights the best one right
   on top of the real board (green = move FROM, yellow = move TO).

This is a first working version. It's built and reasoned about on a
non-Windows machine, so some fine-tuning of sensitivity may be needed
once you try it on your actual site — that's expected and easy (see
the Sensitivity slider in the panel).

IMPORTANT ASSUMPTIONS (tell me if these don't match your site and
I'll adjust):
 - The board does not move or resize once calibrated (don't resize
   the browser window mid-game — if you do, click Recalibrate).
 - At the moment you calibrate, the board is showing the normal
   starting position (all 16 pieces each side, nobody's moved yet).
 - Pawn promotions are assumed to always promote to a Queen.

SETUP
-----
    pip install python-chess pyttsx3

RUN
---
    python Overlay_Hint.pyw
"""

import importlib.util
import subprocess
import sys
from collections import Counter

# On Windows laptops with display scaling (125%, 150%...), screenshots are
# taken in real pixels but an unaware app's window positions are in scaled
# ones, which would put the board outline and arrows in the wrong place.
# Declaring the app scaling-aware makes both use the same real pixels.
if sys.platform == "win32":
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox

# ----------------------------------------------------------------------
# First-run setup: install what's needed, with a small friendly window
# instead of a console, so nothing black/techy-looking ever flashes up.
# This only does anything the very first time this app is ever run.
# ----------------------------------------------------------------------
_NEEDED = {"chess": "python-chess", "PIL": "Pillow", "pyttsx3": "pyttsx3"}
# A packaged (built) app ships every library inside it, so there is nothing to
# install and nothing to fetch from the internet. Only the loose-script version
# ever installs anything, and only the first time. A build made by PyInstaller
# sets sys.frozen; one made by Nuitka defines the __compiled__ global instead.
_BUILT = bool(getattr(sys, "frozen", False)) or ("__compiled__" in globals())
_missing = [] if _BUILT else [pip_name for mod_name, pip_name in _NEEDED.items()
                               if importlib.util.find_spec(mod_name) is None]

if _missing:
    _splash = tk.Tk()
    _splash.title("Chess Hints")
    _splash.geometry("360x120+200+200")
    _splash.resizable(False, False)
    tk.Label(_splash, text="Setting things up for the first time…\nThis only happens once, and takes about a minute.",
              font=("Arial", 11), pady=20, wraplength=320, justify="center").pack(expand=True)
    _splash.update()
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *_missing],
                        check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as _install_error:
        for widget in _splash.winfo_children():
            widget.destroy()
        tk.Label(_splash, text="Setup couldn't finish automatically.\n"
                  "Please tell Claude what this says:\n" + str(_install_error),
                  font=("Arial", 10), fg="#b00020", wraplength=330, justify="center", pady=20).pack(expand=True)
        _splash.mainloop()
        sys.exit(1)
    _splash.destroy()

import json
import math
import os
import random
import shutil
import threading
import time

import chess

try:
    from PIL import ImageGrab
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    SCREEN_CAPTURE_AVAILABLE = True
except Exception:
    SCREEN_CAPTURE_AVAILABLE = False


# ============================================================
# Chess engine code (merged in from chess_engine.py so this is a
# single self-contained script with no sibling .py file needed)
# ============================================================

try:
    import chess.engine
except Exception:
    chess.engine = None

try:
    import pyttsx3
    _tts = pyttsx3.init()
    _tts.setProperty("rate", 170)
    SPEECH_AVAILABLE = True
except Exception:
    SPEECH_AVAILABLE = False
    _tts = None


_IS_BUILT = bool(getattr(sys, "frozen", False)) or ("__compiled__" in globals())


def _resource_dir():
    """Where the app's bundled, read-only files live. PyInstaller unpacks into
    sys._MEIPASS; Nuitka's onefile puts them beside this module's __file__;
    a loose script uses its own folder."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def _data_dir():
    """Where the app keeps the files it writes (settings, the learned piece
    looks, the log). A built app may sit in a read-only place like Program
    Files, so it writes to the user's own app-data folder instead; the loose
    script keeps them beside itself as before."""
    if _IS_BUILT:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        path = os.path.join(base, "Chess Hints")
        try:
            os.makedirs(path, exist_ok=True)
            return path
        except OSError:
            pass
    return os.path.dirname(os.path.abspath(__file__))


def _find_stockfish():
    """Look inside the app's own files first (a built app bundles its own
    stockfish.exe), then on the system PATH, then beside a loose script."""
    for folder in (_resource_dir(), os.path.dirname(os.path.abspath(sys.executable))):
        for name in ("stockfish.exe", "stockfish"):
            candidate = os.path.join(folder, name)
            if os.path.isfile(candidate):
                return candidate
    found = shutil.which("stockfish")
    if found:
        return found
    here = os.path.dirname(os.path.abspath(__file__))
    for name in ("stockfish.exe", "stockfish"):
        candidate = os.path.join(here, name)
        if os.path.isfile(candidate):
            return candidate
    return None


STOCKFISH_PATH = _find_stockfish()

PIECE_VALUES = {
    chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
    chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0,
}
PIECE_NAMES = {
    chess.PAWN: "Pawn", chess.KNIGHT: "Knight", chess.BISHOP: "Bishop",
    chess.ROOK: "Rook", chess.QUEEN: "Queen", chess.KING: "King",
}


def say(text):
    """Speak text out loud in the background, if a voice is available."""
    if not SPEECH_AVAILABLE:
        return

    def _speak():
        try:
            _tts.say(text)
            _tts.runAndWait()
        except Exception:
            pass

    threading.Thread(target=_speak, daemon=True).start()


# ----------------------------------------------------------------------
# Evaluation
# ----------------------------------------------------------------------

# Simplified piece-square tables (White's perspective, a1=index 0 ... h8=index 63).
# These are what actually stop the fallback engine suggesting things like
# "Knight to the corner" — they reward central, active squares and
# penalize passive/edge ones, on top of plain material counting.
_PAWN_PST = [
     0,  0,  0,  0,  0,  0,  0,  0,
    50, 50, 50, 50, 50, 50, 50, 50,
    10, 10, 20, 30, 30, 20, 10, 10,
     5,  5, 10, 25, 25, 10,  5,  5,
     0,  0,  0, 20, 20,  0,  0,  0,
     5, -5,-10,  0,  0,-10, -5,  5,
     5, 10, 10,-20,-20, 10, 10,  5,
     0,  0,  0,  0,  0,  0,  0,  0,
]
_KNIGHT_PST = [
    -50,-40,-30,-30,-30,-30,-40,-50,
    -40,-20,  0,  0,  0,  0,-20,-40,
    -30,  0, 10, 15, 15, 10,  0,-30,
    -30,  5, 15, 20, 20, 15,  5,-30,
    -30,  0, 15, 20, 20, 15,  0,-30,
    -30,  5, 10, 15, 15, 10,  5,-30,
    -40,-20,  0,  5,  5,  0,-20,-40,
    -50,-40,-30,-30,-30,-30,-40,-50,
]
_BISHOP_PST = [
    -20,-10,-10,-10,-10,-10,-10,-20,
    -10,  0,  0,  0,  0,  0,  0,-10,
    -10,  0,  5, 10, 10,  5,  0,-10,
    -10,  5,  5, 10, 10,  5,  5,-10,
    -10,  0, 10, 10, 10, 10,  0,-10,
    -10, 10, 10, 10, 10, 10, 10,-10,
    -10,  5,  0,  0,  0,  0,  5,-10,
    -20,-10,-10,-10,-10,-10,-10,-20,
]
_ROOK_PST = [
     0,  0,  0,  0,  0,  0,  0,  0,
     5, 10, 10, 10, 10, 10, 10,  5,
    -5,  0,  0,  0,  0,  0,  0, -5,
    -5,  0,  0,  0,  0,  0,  0, -5,
    -5,  0,  0,  0,  0,  0,  0, -5,
    -5,  0,  0,  0,  0,  0,  0, -5,
    -5,  0,  0,  0,  0,  0,  0, -5,
     0,  0,  0,  5,  5,  0,  0,  0,
]
_QUEEN_PST = [
    -20,-10,-10, -5, -5,-10,-10,-20,
    -10,  0,  0,  0,  0,  0,  0,-10,
    -10,  0,  5,  5,  5,  5,  0,-10,
     -5,  0,  5,  5,  5,  5,  0, -5,
      0,  0,  5,  5,  5,  5,  0, -5,
    -10,  5,  5,  5,  5,  5,  0,-10,
    -10,  0,  5,  0,  0,  0,  0,-10,
    -20,-10,-10, -5, -5,-10,-10,-20,
]
_KING_PST = [
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -20,-30,-30,-40,-40,-30,-30,-20,
    -10,-20,-20,-20,-20,-20,-20,-10,
     20, 20,  0,  0,  0,  0, 20, 20,
     20, 30, 10,  0,  0, 10, 30, 20,
]
_PST = {
    chess.PAWN: _PAWN_PST, chess.KNIGHT: _KNIGHT_PST, chess.BISHOP: _BISHOP_PST,
    chess.ROOK: _ROOK_PST, chess.QUEEN: _QUEEN_PST, chess.KING: _KING_PST,
}


def evaluate_board(board: chess.Board) -> int:
    if board.is_checkmate():
        return -99999 if board.turn == chess.WHITE else 99999
    if board.is_stalemate() or board.is_insufficient_material():
        return 0

    score = 0
    for square, piece in board.piece_map().items():
        value = PIECE_VALUES[piece.piece_type]
        # White reads the table top-to-bottom as printed; Black uses the
        # mirror image (flip the square vertically) since the tables above
        # are written from White's point of view.
        pst_index = square if piece.color == chess.WHITE else chess.square_mirror(square)
        positional = _PST[piece.piece_type][pst_index]
        if piece.color == chess.WHITE:
            score += value + positional
        else:
            score -= value + positional

    # Small bonus for having more legal moves available (activity/mobility).
    score += 3 * (board.legal_moves.count() if board.turn == chess.WHITE else -board.legal_moves.count())
    return score


def _ordered_moves(board):
    """Look at the most promising-looking moves first so alpha-beta pruning
    cuts away far more of the search tree (captures/promotions tend to
    matter most, so checking them first lets bad branches get skipped
    sooner — this is what lets us search deeper in the same time)."""
    def score(move):
        s = 800 if move.promotion else 0
        captured = board.piece_at(move.to_square)
        if captured:
            attacker = board.piece_at(move.from_square)
            s += 1000 + PIECE_VALUES[captured.piece_type] - PIECE_VALUES[attacker.piece_type] // 10
        return s
    return sorted(board.legal_moves, key=score, reverse=True)


def minimax(board, depth, alpha, beta, maximizing):
    if depth == 0 or board.is_game_over():
        return evaluate_board(board), None
    best_move = None
    if maximizing:
        best_val = -float("inf")
        for move in _ordered_moves(board):
            board.push(move)
            val, _ = minimax(board, depth - 1, alpha, beta, False)
            board.pop()
            if val > best_val:
                best_val, best_move = val, move
            alpha = max(alpha, best_val)
            if beta <= alpha:
                break
        return best_val, best_move
    else:
        best_val = float("inf")
        for move in _ordered_moves(board):
            board.push(move)
            val, _ = minimax(board, depth - 1, alpha, beta, True)
            board.pop()
            if val < best_val:
                best_val, best_move = val, move
            beta = min(beta, best_val)
            if beta <= alpha:
                break
        return best_val, best_move


# ----------------------------------------------------------------------
# Public API
# ----------------------------------------------------------------------

def _open_stockfish():
    """Start Stockfish without a console window.

    Stockfish is a console program. When a windowless app (this one runs
    under pythonw) starts a console program on Windows, Windows gives it
    its own console window by default — which pops up for the half-second
    of analysis and then closes, i.e. a black flash after every move.
    CREATE_NO_WINDOW tells Windows not to do that. On other systems the
    flag doesn't exist and isn't needed, so nothing extra is passed."""
    extra = {}
    if sys.platform == "win32":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    return chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH, **extra)


class EngineService:
    """One Stockfish kept running for the whole session.

    Starting Stockfish means launching a program and loading its ~100 MB
    neural network from disk, which used to happen again for every single
    hint. Now it happens once (in the background, as soon as the app
    opens), and every hint after that goes straight to thinking. It also
    gets several CPU cores instead of one. If it ever crashes, it's
    restarted automatically on the next request."""

    def __init__(self):
        self.lock = threading.Lock()
        self.engine = None
        self.path = None
        self.failed_at = 0.0

    def _start(self):
        self._stop()
        self.path = STOCKFISH_PATH
        self.engine = _open_stockfish()
        threads = max(1, min(4, (os.cpu_count() or 2) - 1))
        try:
            self.engine.configure({"Threads": threads, "Hash": 64})
        except Exception:
            pass
        log(f"stockfish started ({threads} threads)")

    def _stop(self):
        if self.engine is not None:
            try:
                self.engine.quit()
            except Exception:
                try:
                    self.engine.close()
                except Exception:
                    pass
        self.engine = None

    def analyse(self, board, think_time, n):
        with self.lock:
            if self.path == STOCKFISH_PATH and self.engine is None and time.time() - self.failed_at < 30:
                raise RuntimeError("stockfish failed to start recently")
            for attempt in (1, 2):
                try:
                    if self.engine is None or self.path != STOCKFISH_PATH:
                        self._start()
                    return self.engine.analyse(board, chess.engine.Limit(time=think_time), multipv=n)
                except Exception:
                    self._stop()
                    if attempt == 2:
                        self.path = STOCKFISH_PATH
                        self.failed_at = time.time()
                        raise

    def warm_up(self):
        if STOCKFISH_PATH and chess.engine:
            try:
                self.analyse(chess.Board(), 0.05, 1)
            except Exception:
                pass

    def shutdown(self):
        with self.lock:
            self._stop()


ENGINE = EngineService()
import atexit
atexit.register(ENGINE.shutdown)


def get_top_moves(live_board: chess.Board, n=3, think_time=0.5):
    """Return (moves, eval_pawns). See get_top_moves_ex."""
    result, eval_pawns, _ = get_top_moves_ex(live_board, n, think_time)
    return result, eval_pawns


def get_top_moves_ex(live_board: chess.Board, n=3, think_time=0.5):
    """Return (moves, eval_pawns, used_stockfish).

    moves: up to n (move, explanation) pairs, best first, for board.turn.
    eval_pawns: how good the position is for White right now, in roughly
    "pawns" of advantage (positive = White better, negative = Black
    better, 0 = even) — the same kind of number a real chess site's
    evaluation bar shows. None if it couldn't be worked out.

    IMPORTANT: this may run on a background thread while another thread is
    actively reading/pushing moves onto the real game board, so every bit
    of searching here happens on a private COPY — live_board itself is
    never pushed/popped.
    """
    board = live_board.copy()
    if board.is_checkmate():
        return [], (-1000.0 if board.turn == chess.WHITE else 1000.0), True
    if board.is_game_over() or not list(board.legal_moves):
        return [], 0.0, True

    if STOCKFISH_PATH and chess.engine:
        try:
            infos = ENGINE.analyse(board, think_time, n)
            if isinstance(infos, dict):
                infos = [infos]
            moves = [info["pv"][0] for info in infos if info.get("pv")]
            eval_pawns = None
            if infos and infos[0].get("score") is not None:
                cp = infos[0]["score"].white().score(mate_score=100000)
                if cp is not None:
                    eval_pawns = cp / 100.0
            result = [(mv, explain_move(board.copy(), mv)) for mv in moves[:n]]
            return result, eval_pawns, True
        except Exception:
            pass  # fall through to built-in search

    scored = []
    maximizing = board.turn == chess.WHITE
    for move in _ordered_moves(board):
        search_board = board.copy()
        search_board.push(move)
        val, _ = minimax(search_board, 3, -float("inf"), float("inf"), not maximizing)
        scored.append((val, move))
    scored.sort(key=lambda pair: pair[0], reverse=maximizing)
    top = [mv for _, mv in scored[:n]]
    result = [(mv, explain_move(board.copy(), mv)) for mv in top]
    eval_pawns = evaluate_board(board) / 100.0
    return result, eval_pawns, False


def explain_move(board: chess.Board, move: chess.Move) -> str:
    """board is mutated (pushed/popped) internally — always pass a copy
    if the caller still needs the original board afterwards."""
    piece = board.piece_at(move.from_square)
    piece_name = PIECE_NAMES.get(piece.piece_type, "Piece") if piece else "Piece"
    frm = chess.square_name(move.from_square)
    dest = chess.square_name(move.to_square)
    reasons = []

    captured = board.piece_at(move.to_square)
    if captured:
        reasons.append(f"captures the {PIECE_NAMES.get(captured.piece_type, 'piece')}")

    board.push(move)
    if board.is_checkmate():
        reasons.append("is checkmate — wins the game!")
    elif board.is_check():
        reasons.append("puts the king in check")
    board.pop()

    if not reasons:
        reasons.append("improves the position")

    return f"{piece_name} {frm} to {dest} — {', and '.join(reasons)}."


CONFIG_PATH = os.path.join(_data_dir(), "overlay_config.json")
LOG_PATH = os.path.join(_data_dir(), "chess_hints_log.txt")
MEMORY_PATH = os.path.join(_data_dir(), "piece_memory.json")


def log(message):
    """Append a line to a small diagnostics file next to the app. If
    something misbehaves on a real machine, this file says what the app
    saw and decided, instead of anyone having to guess. Capped in size."""
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 200_000:
            os.remove(LOG_PATH)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + str(message) + "\n")
    except Exception:
        pass


# ----------------------------------------------------------------------
# Screen reading: detect which move just happened by diffing the board
# ----------------------------------------------------------------------

def _pixels(img):
    getter = getattr(img, "get_flattened_data", None)
    return list(getter() if getter else img.getdata())


class Frame:
    """One screenshot of the board, boiled down to:
      cells:  a small grayscale fingerprint of each of the 64 squares
              (used to notice WHICH squares changed), and
      energy: how much sharp detail sits in the middle of each square.
              Pieces have crisp outlines; an empty square is flat color
              (even when the site tints it as a highlight). This is what
              lets the app tell occupied from empty squares, and so
              recognise takebacks, new games and double moves.
    Squares are listed left-to-right, top-to-bottom as seen on screen."""
    __slots__ = ("cells", "energy", "img", "_views")

    def __init__(self, cells, energy=None, img=None):
        self.cells = cells
        self.energy = energy
        self.img = img          # grayscale picture of the board, kept briefly for piece recognition
        self._views = None

    def drop_image(self):
        """Keep the small fingerprints, free the full picture (frames are
        stored for every position so takebacks can be recognised)."""
        self.img = None
        self._views = None


def frame_from_image(img):
    color_img = img if img.mode == "RGB" else img.convert("RGB")
    img = img.convert("L")
    w, h = img.size
    cw, ch = w / 8, h / 8
    cells, energy = [], []
    for row in range(8):
        for col in range(8):
            x0, y0, x1, y1 = int(col * cw), int(row * ch), int((col + 1) * cw), int((row + 1) * ch)
            cell = img.crop((x0, y0, x1, y1))
            cells.append(_pixels(cell.resize((16, 16))))
            iw, ih = x1 - x0, y1 - y0
            # the middle of the square only — corners often hold coordinate labels
            inner = cell.crop((int(iw * 0.18), int(ih * 0.18), int(iw * 0.82), int(ih * 0.82))).resize((16, 16))
            p = _pixels(inner)
            e = sum(abs(p[i] - p[i + 1]) for i in range(256) if i % 16 != 15)
            e += sum(abs(p[i] - p[i + 16]) for i in range(240))
            energy.append(e / 480.0)
    return Frame(cells, energy, color_img)


def grab_screen(bbox=None):
    """Screenshot in desktop coordinates, covering every monitor on Windows."""
    if sys.platform == "win32":
        return ImageGrab.grab(bbox=bbox, all_screens=True)
    return ImageGrab.grab(bbox=bbox) if bbox else ImageGrab.grab()


def capture_cells(bbox):
    return frame_from_image(grab_screen(bbox))


def grab_frame(bbox):
    data = capture_cells(bbox)
    return data if isinstance(data, Frame) else Frame(data, None)


def screen_index_to_square(index, human_plays_white):
    """Map a 0..63 screen-reading index (row-major, top-left first) to a
    chess.Square, accounting for board orientation."""
    row, col = divmod(index, 8)
    if human_plays_white:
        file, rank = col, 7 - row          # a8 at top-left
    else:
        file, rank = 7 - col, row          # h1 at top-left (board flipped)
    return chess.square(file, rank)


def square_change(new, old, i, sensitivity, energy_step):
    """How strongly square i changed between two screenshots, and whether
    that counts as a change. Uses both the brightness fingerprint and the
    amount of sharp detail: a white piece with a black outline on a light
    square can average out to nearly the same brightness as the empty
    square, but its sharp outline is unmistakable."""
    d = cell_diff(new.cells[i], old.cells[i])
    if new.energy is not None and old.energy is not None:
        e = abs(new.energy[i] - old.energy[i])
        return d + e, (d > sensitivity or e > energy_step)
    return d, d > sensitivity


def cell_diff(a, b):
    """Average per-pixel difference between two square fingerprints."""
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def fingerprint_changed(a, b, threshold=18):
    diff = sum(abs(x - y) for x, y in zip(a, b)) / len(a)
    return diff > threshold


# ----------------------------------------------------------------------
# Config persistence
# ----------------------------------------------------------------------

def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w") as f:
            json.dump(cfg, f)
    except Exception:
        pass


# ----------------------------------------------------------------------
# Auto-detecting the board from a single click, by finding the repeating
# light/dark checkerboard pattern around it. See the long comment at the
# top of detect_board_bbox for how this actually works; the short version
# is: this is a best-effort heuristic that's right most of the time for
# a click near the middle of the board, which is why it's always paired
# with a quick visual confirmation before being trusted (see
# AutoCalibrator below), and falls back to the exact manual method
# (click the two corners) whenever it isn't confident.
# ----------------------------------------------------------------------

def _period_score(samples, period, stride):
    diffs = [abs(samples[i] - samples[i + period]) for i in range(0, len(samples) - period, stride)]
    if len(diffs) < 10:
        return None
    return sum(diffs) / len(diffs)


def _best_period(samples, min_period=40, max_period=330, stride=2):
    # min_period=40 means a minimum cell size of 20px — real chessboards
    # are never rendered smaller than that in practice, and allowing
    # smaller periods was letting small, spurious, coincidentally-tight
    # patterns (near page edges/background) masquerade as a board.
    n = len(samples)
    max_period = min(max_period, n // 3)
    best_period, best_score = None, None
    for period in range(min_period, max_period):
        score = _period_score(samples, period, stride)
        if score is None:
            continue
        if best_score is None or score < best_score:
            best_score, best_period = score, period
    if best_period is None:
        return None, None

    refine_lo, refine_hi = max(min_period, best_period - 3), min(max_period, best_period + 4)
    best_period2, best_score2 = best_period, _period_score(samples, best_period, 1)
    for period in range(refine_lo, refine_hi):
        score = _period_score(samples, period, 1)
        if score is not None and (best_score2 is None or score < best_score2):
            best_score2, best_period2 = score, period
    return best_period2, best_score2


_CONFIDENT_SCORE = 9.0  # average pixel-value difference; near 0 means a very clean repeat.


def _best_period_adaptive(get_window):
    """Try several sample windows (get_window(lo, hi) returns the 1D
    samples spanning from `lo` to `hi` units from the click point) and
    take a consensus across all of them, including one-sided windows for
    when the click is near a board edge (every symmetric window spills
    into background on one side in that case, corrupting the score)."""
    spans = [
        (-100, 100), (-160, 160), (-220, 220), (-300, 300), (-420, 420), (-600, 600),
        (0, 250), (0, 350), (0, 450), (0, 550), (0, 800),
        (-250, 0), (-350, 0), (-450, 0), (-550, 0), (-800, 0),
    ]
    candidates = []
    for lo, hi in spans:
        samples = get_window(lo, hi)
        if len(samples) < 60 or (max(samples) - min(samples)) < 25:
            continue
        period, score = _best_period(samples)
        if period is not None and score is not None and score <= _CONFIDENT_SCORE:
            candidates.append((period, score))
    if not candidates:
        return None

    _STRONG_SCORE = 2.0
    strong = [p for p, s in candidates if s <= _STRONG_SCORE]
    if strong:
        best_by_score = min(candidates, key=lambda ps: ps[1] if ps[0] in strong else float("inf"))
        return best_by_score[0]

    counts = Counter(p for p, _ in candidates)
    top_count = max(counts.values())
    tied = [p for p, c in counts.items() if c == top_count]
    if len(tied) == 1:
        return tied[0]
    avg_score = {p: sum(s for pp, s in candidates if pp == p) / counts[p] for p in tied}
    return min(tied, key=lambda p: avg_score[p])


def _find_anchor(line, pos, cell_size, search_radius):
    base = line[pos]
    for d in range(1, min(cell_size, search_radius)):
        if pos - d < 0:
            break
        if abs(line[pos - d] - base) > 18:
            return pos - d + 1
    return pos - cell_size // 2


def detect_board_bbox(gray_img, click_x, click_y, cell_hint=None):
    """gray_img: a PIL 'L' (grayscale) image of the relevant screen area,
    with click_x/click_y in that image's own coordinates.
    Returns (left, top, right, bottom) or None if detection isn't confident."""
    w, h = gray_img.size
    if not (0 <= click_x < w and 0 <= click_y < h):
        return None

    def row_window(lo, hi):
        x0, x1 = max(0, click_x + lo), min(w, click_x + hi)
        return [] if x1 <= x0 else list(gray_img.crop((x0, click_y, x1, click_y + 1)).getdata())

    # Chess pieces sit on specific RANKS, not specific files — so a
    # horizontal scan along an empty rank stays clean no matter how far
    # it extends, but a vertical scan inevitably runs into a piece-filled
    # rank within a cell or two. So: derive cell size from the robust
    # horizontal direction only, and reuse it for vertical — squares are
    # always perfectly square, so this is exact, not a compromise.
    if cell_hint:
        cell = float(cell_hint)   # already measured (e.g. by the full-screen search)
    else:
        period_x = _best_period_adaptive(row_window)
        if period_x is None:
            return None
        cell = period_x / 2.0
    if cell < 8:
        return None

    half = int(cell) + 40
    row_x0, row_x1 = max(0, click_x - half), min(w, click_x + half)
    col_y0, col_y1 = max(0, click_y - half), min(h, click_y + half)
    row = list(gray_img.crop((row_x0, click_y, row_x1, click_y + 1)).getdata())
    col = list(gray_img.crop((click_x, col_y0, click_x + 1, col_y1)).getdata())

    local_x = click_x - row_x0
    local_y = click_y - col_y0
    anchor_x = row_x0 + _find_anchor(row, local_x, int(cell), int(cell) + 2)
    anchor_y = col_y0 + _find_anchor(col, local_y, int(cell), int(cell) + 2)

    anchor_cx = anchor_x + cell / 2
    anchor_cy = anchor_y + cell / 2
    color_a = color_b = None

    def _matches(color, expect_a):
        # Deliberately tight: page backgrounds can coincidentally be close
        # in grayscale to a light square's color (e.g. a white page behind
        # cream squares), so this has to be stricter than it might seem.
        target = color_a if expect_a else color_b
        return abs(color - target) < 10

    # Each square's color is read from a thin band along the TOP of the
    # rank (median of a stretch across the square), where pieces don't
    # reach — so columns can be counted mid-game, not only on empty ranks.
    band_y = int(anchor_y + max(2, cell * 0.08))

    def band_color(cx):
        xs = [x for x in range(int(cx - cell * 0.3), int(cx + cell * 0.3)) if 0 <= x < w]
        if not xs or not (0 <= band_y < h):
            return None
        vals = sorted(gray_img.getpixel((x, band_y)) for x in xs)
        return vals[len(vals) // 2]

    color_a = band_color(anchor_cx)
    color_b = band_color(anchor_cx + cell) if anchor_cx + cell < w else band_color(anchor_cx - cell)
    if color_a is None or color_b is None or abs(color_a - color_b) < 12:
        return None

    def count_cells(direction):
        count = 0
        for i in range(1, 12):
            cx = anchor_cx + direction * i * cell
            if not (0 <= cx < w):
                break
            v = band_color(cx)
            if v is None or not _matches(v, expect_a=(i % 2 == 0)):
                break
            count += 1
        return count

    left_cells = count_cells(-1)
    right_cells = count_cells(1)

    # Vertical: count ranks the same way, reading each rank's square color
    # from the band along ITS top edge (above the pieces), at this column.
    def rank_color(rank_top, cx=None):
        cx = anchor_cx if cx is None else cx
        y = int(rank_top + max(2, cell * 0.08))
        xs = [x for x in range(int(cx - cell * 0.3), int(cx + cell * 0.3)) if 0 <= x < w]
        if not xs or not (0 <= y < h):
            return None
        vals = sorted(gray_img.getpixel((x, y)) for x in xs)
        return vals[len(vals) // 2]

    va = rank_color(anchor_y)
    if va is None or abs(va - color_a) >= 10:
        return None

    def count_rows(direction):
        count = 0
        for i in range(1, 12):
            top = anchor_y + direction * i * cell
            # this column first; a neighbor if a highlight happens to sit here
            ok = False
            for dc in (0, 1, -1):
                v = rank_color(top, anchor_cx + dc * cell)
                expect_a = (i + dc) % 2 == 0
                if v is not None and abs(v - (color_a if expect_a else color_b)) < 10:
                    ok = True
                    break
            if not ok:
                break
            count += 1
        return count

    up_rows, down_rows = count_rows(-1), count_rows(1)
    cols_total = left_cells + right_cells + 1
    if cols_total != 8 or up_rows + down_rows + 1 != 8:
        return None

    left = anchor_x - left_cells * cell
    right = anchor_x + (right_cells + 1) * cell
    top = anchor_y - up_rows * cell
    bottom = anchor_y + (down_rows + 1) * cell
    bbox = refine_bbox(gray_img, (int(round(left)), int(round(top)), int(round(right)), int(round(bottom))))
    return bbox if grid_fits(gray_img, bbox) else None


def refine_bbox(gray_img, bbox):
    """Snap a roughly found board onto the exact square edges. Along the
    clean bands near the top of every rank (and near the left of every
    file) the color flips sharply at each square edge; slide and stretch a
    9-line grid until its lines sit on the strongest flips. Bevels and
    outlines inside squares don't line up across the whole board, so they
    lose out to the real edges."""
    w, h = gray_img.size
    l, t, r, b = bbox
    cell = (r - l) / 8.0
    m = int(cell * 0.2) + 3

    def fit(profile, start, size):
        best = (-1.0, start, size)
        steps = [size + d * 0.25 for d in range(-12, 13)]
        for s in steps:
            for a in range(start - m, start + m + 1):
                score = sum(profile.get(int(round(a + k * s)), 0) for k in range(9))
                if score > best[0]:
                    best = (score, a, s)
        return best[1], best[2]

    # vertical edges, measured along each rank's top band
    ys = [int(t + k * cell + max(2, cell * 0.08)) for k in range(8)]
    ys = [y for y in ys if 0 <= y < h]
    rows = [_pixels(gray_img.crop((0, y, w, y + 1))) for y in ys]
    xprof = {}
    for x in range(max(1, l - m - 2), min(w - 1, r + m + 3)):
        xprof[x] = sum(abs(row[x + 1] - row[x - 1]) for row in rows)
    new_l, new_cw = fit(xprof, l, cell)

    # horizontal edges, measured along each file's left band
    xs = [int(new_l + k * new_cw + max(2, new_cw * 0.08)) for k in range(8)]
    xs = [x for x in xs if 0 <= x < w]
    cols = [_pixels(gray_img.crop((x, 0, x + 1, h))) for x in xs]
    yprof = {}
    for y in range(max(1, t - m - 2), min(h - 1, b + m + 3)):
        yprof[y] = sum(abs(col[y + 1] - col[y - 1]) for col in cols)
    new_t, new_ch = fit(yprof, t, (b - t) / 8.0)
    return (int(round(new_l)), int(round(new_t)), int(round(new_l + 8 * new_cw)), int(round(new_t + 8 * new_ch)))


def grid_fits(gray_img, bbox):
    """Final check of a found board: across the WHOLE 8x8 grid, each
    square's top band must show the light or dark color it should. A box
    shifted by part of a square, or one that strays onto a page background
    that happens to look like a dark square, fails this at once. A few
    misses are allowed for last-move highlights."""
    w, h = gray_img.size
    l, t, r, b = bbox
    if l < 0 or t < 0 or r > w or b > h:
        return False
    cell = (r - l) / 8.0
    if cell < 8 or abs((b - t) - (r - l)) > max(4, cell * 0.25):
        return False
    # Each square is checked in two thin bands, near its top AND near its
    # bottom (pieces stand in between). Both must show the square's color:
    # a box shifted by part of a square puts those two bands in different
    # real squares, so they disagree.
    bands, bottoms = [], []
    for row in range(8):
        y_top = int(t + row * (b - t) / 8.0 + max(2, cell * 0.08))
        y_bot = int(t + (row + 1) * (b - t) / 8.0 - max(2, cell * 0.06))
        for col in range(8):
            cx = l + (col + 0.5) * cell
            xs = range(int(cx - cell * 0.3), int(cx + cell * 0.3))
            vals = sorted(gray_img.getpixel((x, y_top)) for x in xs)
            bands.append(((row + col) % 2, vals[len(vals) // 2]))
            vals = sorted(gray_img.getpixel((x, y_bot)) for x in xs)
            bottoms.append(((row + col) % 2, vals[len(vals) // 2]))
    typical = {}
    for parity in (0, 1):
        vals = sorted(v for p, v in bands if p == parity)
        typical[parity] = vals[len(vals) // 2]
    if abs(typical[0] - typical[1]) < 12:
        return False
    misses = sum(1 for p, v in bands + bottoms if abs(v - typical[p]) >= 10)
    if misses > 10:
        return False

    # Beyond each edge there must NOT be more checkerboard: if the pattern
    # carries on past an edge, the box sits part of a square off.
    def band(x_center, y_top):
        y = int(y_top + max(2, cell * 0.08))
        xs = [x for x in range(int(x_center - cell * 0.3), int(x_center + cell * 0.3)) if 0 <= x < w]
        if not xs or not (0 <= y < h):
            return None
        vals = sorted(gray_img.getpixel((x, y)) for x in xs)
        return vals[len(vals) // 2]

    def continues(samples):
        hits = sum(1 for parity, v in samples if v is not None and abs(v - typical[parity]) < 10)
        return hits >= 6

    rank_h = (b - t) / 8.0
    above = [((-1 + col) % 2, band(l + (col + 0.5) * cell, t - rank_h)) for col in range(8)]
    below = [((8 + col) % 2, band(l + (col + 0.5) * cell, b)) for col in range(8)]
    left = [((row - 1) % 2, band(l - 0.5 * cell, t + row * rank_h)) for row in range(8)]
    right = [((row + 8) % 2, band(r + 0.5 * cell, t + row * rank_h)) for row in range(8)]
    return not any(continues(s) for s in (above, below, left, right))


def detect_board_bbox_near(gray_img, click_x, click_y, cell_hint=None):
    """Like detect_board_bbox, but retries a few nearby points first if the
    exact click doesn't give a confident result — real clicks are rarely
    pixel-perfect, so this cheaply rescues borderline cases."""
    offsets = [(0, 0), (-15, 0), (15, 0), (0, -15), (0, 15),
               (-25, -25), (25, 25), (-25, 25), (25, -25)]
    for dx, dy in offsets:
        result = detect_board_bbox(gray_img, click_x + dx, click_y + dy, cell_hint)
        if result is not None:
            return result
    return None


# Reference pictures of the pieces on the site this was made for (from its
# own screenshot). More are learned while watching games.
BUILTIN_PIECES = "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"

# ----------------------------------------------------------------------
# Recognising pieces, so the app can join a game at any move
# ----------------------------------------------------------------------

PATCH = 32          # every square is shrunk to 32x32 pixels before comparing
_NEUTRAL = 128      # what "no piece here" is painted as inside a patch
_PIECE_T = 10       # how far from the square's own color a pixel must be to count as piece
                    # (rises automatically on textured squares, see square_view)
OCC_FRACTION = 0.07  # share of a square's middle that must be "piece" to count as occupied
_SYMBOLS = "PNBRQKpnbrqk"


class SquareView:
    """One square, boiled down for recognition:
      patch: 32x32 picture of just the piece, with the square's own color
             (light, dark or highlighted) replaced by neutral gray, so the
             same piece looks the same on any square
      occ:   how much of the square's middle is piece (0 = empty)
      tone:  brightness at the very center (white pieces bright, black dark)
      base:  the square's own brightness
      color: the square's own color (used to spot last-move highlights,
             which often change a square's color more than its brightness)
      shade: 0 for light squares, 1 for dark"""
    __slots__ = ("patch", "occ", "tone", "base", "shade", "color")


def square_view(sq_img, shade):
    small = sq_img.convert("RGB").resize((PATCH, PATCH), Image.BOX)
    p = small.convert("L")
    a, b = 2, PATCH - 3  # a ring just inside the edge: almost always bare square
    ring = (_pixels(p.crop((a, a, b + 1, a + 1))) + _pixels(p.crop((a, b, b + 1, b + 1)))
            + _pixels(p.crop((a, a + 1, a + 1, b))) + _pixels(p.crop((b, a + 1, b + 1, b))))
    ring.sort()
    base = ring[len(ring) // 2]
    # A black piece on a dark square can be only ~15 shades darker than the
    # square, so the cutoff has to be low — but on a textured square (wood
    # grain etc.) it rises with the square's own variation.
    spread = sorted(abs(v - base) for v in ring)[len(ring) // 2]
    t = max(_PIECE_T, 2 * spread)
    patch = p.point([v if abs(v - base) > t else _NEUTRAL for v in range(256)])
    mask = p.point([255 if abs(v - base) > t else 0 for v in range(256)])
    for img, fill in ((patch, _NEUTRAL), (mask, 0)):
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, 6, 7), fill=fill)                       # coordinate-label corners
        d.rectangle((PATCH - 7, PATCH - 7, PATCH - 1, PATCH - 1), fill=fill)
        d.rectangle((0, 0, PATCH - 1, PATCH - 1), outline=fill)    # bevel / grid lines
    v = SquareView()
    v.patch = patch
    v.occ = ImageStat.Stat(mask.crop((5, 5, PATCH - 5, PATCH - 5))).mean[0] / 255.0
    v.tone = ImageStat.Stat(p.crop((11, 11, 21, 21))).mean[0]
    v.base = base
    v.shade = shade
    # the square's color, from the same bare ring
    a, b = 2, PATCH - 3
    ring_rgb = (_pixels(small.crop((a, a, b + 1, a + 1))) + _pixels(small.crop((a, b, b + 1, b + 1)))
                + _pixels(small.crop((a, a + 1, a + 1, b))) + _pixels(small.crop((b, a + 1, b + 1, b))))
    v.color = tuple(sorted(c[k] for c in ring_rgb)[len(ring_rgb) // 2] for k in range(3))
    return v


def frame_views(frame):
    """The 64 SquareViews of a screenshot (computed once, then cached)."""
    if frame._views is None:
        if frame.img is None:
            return None
        w, h = frame.img.size
        cw, ch = w / 8, h / 8
        views = []
        for i in range(64):
            row, col = divmod(i, 8)
            box = (int(col * cw), int(row * ch), int((col + 1) * cw), int((row + 1) * ch))
            # top-left square is light on every correctly set-up board
            views.append(square_view(frame.img.crop(box), (row + col) % 2))
        frame._views = views
    return frame._views


def patch_distance(a, b):
    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]


class PieceMemory:
    """Reference pictures of each kind of piece on this site.

    Starts with pictures taken from the site's own pieces (built in), and
    adds more every time it watches a position it's sure about, so it keeps
    getting better and also learns a new piece style on its own. Saved to
    piece_memory.json next to the app."""

    MAX_PER = 4  # pictures kept per piece per square shade

    def __init__(self, path=None, builtin=True):
        self.path = path
        self.learned = {}   # (symbol, shade) -> [Image]
        self.builtin = {}
        self.unsaved = 0
        if builtin:
            self.builtin = _decode_samples(BUILTIN_PIECES)
        if path:
            self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.learned = _decode_samples(data.get("samples", ""))
        except Exception:
            self.learned = {}

    def save(self):
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "samples": _encode_samples(self.learned)}, f)
            os.replace(tmp, self.path)
            self.unsaved = 0
        except Exception as e:
            log(f"couldn't save piece memory: {e!r}")

    def has_any(self):
        return bool(self.learned or self.builtin)

    def classify(self, view):
        """[(distance, symbol)] best first, one entry per kind of piece."""
        best = {}
        for pool in (self.learned, self.builtin):
            for (sym, shade), imgs in pool.items():
                penalty = 0.0 if shade == view.shade else 1.5
                for img in imgs:
                    d = patch_distance(view.patch, img) + penalty
                    if d < best.get(sym, 1e9):
                        best[sym] = d
        return sorted((d, s) for s, d in best.items())

    def learn(self, view, symbol):
        key = (symbol, view.shade)
        imgs = self.learned.setdefault(key, [])
        if any(patch_distance(view.patch, im) < 2.5 for im in imgs):
            return  # already have a picture just like this one
        imgs.append(view.patch.copy())
        if len(imgs) > self.MAX_PER:
            imgs.pop(0)
        self.unsaved += 1


def _encode_samples(pool):
    import base64
    import zlib
    raw = bytearray()
    for (sym, shade), imgs in sorted(pool.items()):
        for img in imgs:
            raw += sym.encode() + bytes([shade]) + img.tobytes()
    return base64.b64encode(zlib.compress(bytes(raw), 9)).decode()


def _decode_samples(text):
    import base64
    import zlib
    pool = {}
    if not text:
        return pool
    try:
        raw = zlib.decompress(base64.b64decode(text))
    except Exception:
        return pool
    size = 2 + PATCH * PATCH
    for k in range(0, len(raw) - size + 1, size):
        sym, shade = chr(raw[k]), raw[k + 1]
        if sym in _SYMBOLS and shade in (0, 1):
            img = Image.frombytes("L", (PATCH, PATCH), raw[k + 2:k + size])
            pool.setdefault((sym, shade), []).append(img)
    return pool


class ReadResult:
    __slots__ = ("board", "white_bottom", "turn_from", "how")

    def __init__(self, board, white_bottom, turn_from, how):
        self.board, self.white_bottom, self.turn_from, self.how = board, white_bottom, turn_from, how


# Measured on the site's own pieces vs a different piece style: a typical
# square matches its reference at 4-8 (other style: 20-23) and the worst
# square at most ~19 (other style: never under 23).
_TYPICAL_DIST = 13.0
_MAX_DIST = 21.0


def _occupied_indexes(views):
    return [i for i in range(64) if views[i].occ > OCC_FRACTION]


def _color_split(views, occ):
    """White/black for each occupied screen index, from the brightness at
    the center of the square (white pieces are bright, black ones dark)."""
    tones = sorted(views[i].tone for i in occ)
    cut = 128.0
    if len(tones) >= 2:
        gaps = [(tones[k + 1] - tones[k], k) for k in range(len(tones) - 1)]
        gap, k = max(gaps)
        if gap > 40:
            cut = (tones[k] + tones[k + 1]) / 2
    return {i: views[i].tone > cut for i in occ}


def _orientation(colors, white_bottom_hint):
    """Which side is at the bottom of the screen: the one whose pieces sit
    lower on average. Returns (white_bottom, sure)."""
    def mean_row(want_white):
        rows = [i // 8 for i, w in colors.items() if w == want_white]
        return sum(rows) / len(rows) if rows else 3.5
    w, b = mean_row(True), mean_row(False)
    if abs(w - b) < 0.35:
        return white_bottom_hint, False
    return w > b, True


def _highlighted(views):
    """Screen indexes whose square color is unusual for their shade —
    usually the site marking the last move."""
    out = []
    for shade in (0, 1):
        idx = [i for i in range(64) if views[i].shade == shade]
        typical = tuple(sorted(views[i].color[k] for i in idx)[len(idx) // 2] for k in range(3))
        out += [i for i in idx if max(abs(views[i].color[k] - typical[k]) for k in range(3)) > 14]
    return out


def _finish_board(piece_map, white_bottom, views):
    """Turn a piece placement into a full position: whose turn, castling."""
    board = chess.Board(None)
    board.set_piece_map(piece_map)
    if len(board.pieces(chess.KING, chess.WHITE)) != 1 or len(board.pieces(chess.KING, chess.BLACK)) != 1:
        return None, None
    for color in (chess.WHITE, chess.BLACK):
        if len(board.pieces(chess.PAWN, color)) > 8 or chess.popcount(board.occupied_co[color]) > 16:
            return None, None
    if board.pieces(chess.PAWN, chess.WHITE) & (chess.BB_RANK_1 | chess.BB_RANK_8) or \
            board.pieces(chess.PAWN, chess.BLACK) & (chess.BB_RANK_1 | chess.BB_RANK_8):
        return None, None

    # castling: allowed if king and rook are still on their home squares
    rights = ""
    if board.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE):
        if board.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights += "K"
        if board.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights += "Q"
    if board.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK):
        if board.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights += "k"
        if board.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights += "q"
    board.set_castling_fen(rights or "-")

    # whose turn: the side that didn't make the highlighted last move;
    # else the side in check; else assume it's the turn of the player at
    # the bottom of the screen (he opens the app when he's thinking)
    turn, turn_from = white_bottom, "guess"
    movers = set()
    for i in _highlighted(views):
        p = board.piece_at(screen_index_to_square(i, white_bottom))
        if p:
            movers.add(p.color)
    if len(movers) == 1:
        turn, turn_from = (not movers.pop()), "highlight"
    else:
        for color in (chess.WHITE, chess.BLACK):
            board.turn = color
            if board.is_check():
                turn, turn_from = color, "check"
                break
    board.turn = turn
    if not board.is_valid():
        board.turn = not turn
        if not board.is_valid():
            return None, None
        turn_from = "check"
    return board, turn_from


def read_position(frame, memory, white_bottom_hint=True):
    """Work out the whole position from one screenshot of the board.
    Returns a ReadResult, or None if it can't be read with confidence."""
    views = frame_views(frame)
    if views is None:
        return None
    occ = _occupied_indexes(views)
    if not (3 <= len(occ) <= 32):
        return None

    # 1. recognise each piece from the reference pictures
    if memory is not None and memory.has_any():
        labels = {}
        for i in occ:
            ranked = memory.classify(views[i])
            if not ranked:
                break
            labels[i] = ranked
        dists = sorted(labels[i][0][0] for i in labels)
        if (len(labels) == len(occ) and dists[-1] <= _MAX_DIST
                and dists[len(dists) // 2] <= _TYPICAL_DIST):
            colors = {i: labels[i][0][1].isupper() for i in occ}
            wb, sure = _orientation(colors, white_bottom_hint)
            for white_bottom in ([wb, not wb] if not sure else [wb]):
                pm = {screen_index_to_square(i, white_bottom): chess.Piece.from_symbol(labels[i][0][1])
                      for i in occ}
                board, turn_from = _finish_board(pm, white_bottom, views)
                if board is not None:
                    return ReadResult(board, white_bottom, turn_from, "pieces")

    # 2. near the start of a game, an unfamiliar piece style is fine: find
    #    which game positions have exactly these white and black squares
    colors = _color_split(views, occ)
    found = []
    for white_bottom in (True, False):
        wbb = bbb = 0
        for i in occ:
            sq = chess.BB_SQUARES[screen_index_to_square(i, white_bottom)]
            if colors[i]:
                wbb |= sq
            else:
                bbb |= sq
        for board in search_from_start(wbb, bbb):
            found.append((board, white_bottom))
    if not found:
        return None
    if len(found) > 1:
        found.sort(key=lambda bw: _consistency(bw[0], bw[1], views, memory))
    board, white_bottom = found[0]
    return ReadResult(board, white_bottom, "search", "opening")


def _consistency(board, white_bottom, views, memory):
    """How well a candidate position fits the pictures: squares with the
    same kind of piece should look alike (lower is better)."""
    groups = {}
    for i in range(64):
        p = board.piece_at(screen_index_to_square(i, white_bottom))
        if p:
            groups.setdefault((p.symbol(), views[i].shade), []).append(views[i].patch)
    total, n = 0.0, 0
    for pats in groups.values():
        for a in range(len(pats)):
            for b in range(a + 1, len(pats)):
                total += patch_distance(pats[a], pats[b])
                n += 1
    score = total / n if n else 0.0
    if memory is not None and memory.has_any():
        for i in range(64):
            p = board.piece_at(screen_index_to_square(i, white_bottom))
            if p:
                ranked = dict((s, d) for d, s in memory.classify(views[i]))
                score += 0.2 * ranked.get(p.symbol(), 30.0)
    return score


def search_from_start(white_bb, black_bb, max_plies=10, time_limit=1.5):
    """All positions within max_plies of the start whose white and black
    pieces stand on exactly these squares (iterative deepening, pruned:
    one move changes at most 2 squares, or 4 when castling)."""
    started = time.time()
    results = {}

    def diff(b):
        return chess.popcount(b.occupied_co[chess.WHITE] ^ white_bb) + chess.popcount(b.occupied_co[chess.BLACK] ^ black_bb)

    def dfs(b, rem, seen):
        if time.time() - started > time_limit:
            raise TimeoutError
        d = diff(b)
        if rem == 0:
            if d == 0:
                results.setdefault((b.board_fen(), b.turn), b.copy(stack=False))
            return
        if d > 2 * rem + 4:
            return
        key = (b.board_fen(), b.turn, b.castling_rights)
        if seen.get(key, -1) >= rem:
            return
        seen[key] = rem
        for mv in b.legal_moves:
            b.push(mv)
            dfs(b, rem - 1, seen)
            b.pop()

    start_diff = diff(chess.Board())
    if start_diff == 0:
        return [chess.Board()]
    try:
        for plies in range(max(1, (start_diff - 4 + 1) // 2), max_plies + 1):
            dfs(chess.Board(), plies, {})
            if results:
                # the same squares can't come from an odd and an even number
                # of moves at once in practice; first depth found is the answer
                break
    except TimeoutError:
        pass
    return list(results.values())


def looks_like_board(frame):
    """A believable chess position: 3-32 pieces, some bright and some dark."""
    views = frame_views(frame)
    if views is None:
        return False
    occ = _occupied_indexes(views)
    if not (3 <= len(occ) <= 32):
        return False
    colors = _color_split(views, occ)
    return any(colors.values()) and not all(colors.values())


def bottom_side_guess(frame, hint=True):
    """Which color is at the bottom of the screen, guessed from where the
    bright and dark pieces stand."""
    views = frame_views(frame)
    if views is None:
        return hint
    occ = _occupied_indexes(views)
    if not occ:
        return hint
    wb, _ = _orientation(_color_split(views, occ), hint)
    return wb


# ----------------------------------------------------------------------
# Seeing which squares have pieces, and finding the board automatically
# ----------------------------------------------------------------------

class OccupancyModel:
    """Learns, from this particular site's board, how much detail an
    occupied square has compared to an empty one, then uses that to read
    which squares have pieces on them. Keeps learning as the game goes on
    (only from screenshots it's sure about), so it adapts to the board's
    look. If the two can't be told apart cleanly — e.g. a heavily textured
    board — it reports "unsure" and the app falls back to its older method."""

    def __init__(self):
        self.occ, self.empty = [], []
        self.threshold = None

    def reset(self):
        self.occ, self.empty, self.threshold = [], [], None

    def learn(self, frame, board, hpw):
        if frame.energy is None:
            return
        for i, e in enumerate(frame.energy):
            (self.occ if board.piece_at(screen_index_to_square(i, hpw)) else self.empty).append(e)
        self.occ, self.empty = self.occ[-640:], self.empty[-640:]
        o, e = sorted(self.occ), sorted(self.empty)
        if len(o) < 16 or len(e) < 16:
            self.threshold = None
            return
        low_occupied = o[int(len(o) * 0.03)]
        high_empty = e[int(len(e) * 0.97)]
        self.threshold = (low_occupied + high_empty) / 2 if low_occupied > high_empty * 1.5 + 1.0 else None

    def mask(self, frame, hpw):
        """Bitmask of squares that look occupied, or None if unsure."""
        if self.threshold is None or frame.energy is None:
            return None
        m = 0
        for i, e in enumerate(frame.energy):
            if e > self.threshold:
                m |= chess.BB_SQUARES[screen_index_to_square(i, hpw)]
        return m


def looks_like_start_position(frame):
    """True if the two rows at each end look full and the middle four look
    empty, with a clear gap between the two — the unmistakable shape of a
    chessboard at the start of a game. Also guesses which color is at the
    bottom of the screen (None if it can't tell)."""
    if frame.energy is None:
        return False, None
    full = [frame.energy[i] for i in range(64) if i // 8 in (0, 1, 6, 7)]
    empty = [frame.energy[i] for i in range(64) if i // 8 in (2, 3, 4, 5)]
    if not (min(full) > max(empty) * 1.5 + 1.0):
        return False, None

    # Which side is white? White pieces are mostly light pixels and black
    # pieces mostly dark ones, so compare the middles of the end rows.
    def piece_tone(row):
        tones = []
        for col in range(8):
            cell = frame.cells[row * 8 + col]
            n = int(len(cell) ** 0.5)
            center = [cell[y * n + x] for y in range(n // 4, 3 * n // 4) for x in range(n // 4, 3 * n // 4)]
            tones.append(sum(center) / len(center))
        return sum(tones) / len(tones)
    top, bottom = piece_tone(0) + piece_tone(1), piece_tone(6) + piece_tone(7)
    if abs(top - bottom) < 20:
        return True, None
    return True, bottom > top


def _row_runs(row, tol=7):
    """Split one row of pixels into runs of near-constant brightness."""
    runs = []
    start, ref, total, n = 0, row[0], row[0], 1
    for x in range(1, len(row)):
        v = row[x]
        if abs(v - ref) <= tol:
            total += v
            n += 1
        else:
            runs.append((start, n, total / n))
            start, ref, total, n = x, v, v, 1
    runs.append((start, n, total / n))
    return runs


def _checker_sequences(row):
    """Find stretches of a row that look like a chessboard's rank: 6+ long
    runs alternating between two colors, evenly spaced. Spacing is measured
    between the MIDDLES of the runs, with tolerance proportional to the
    square size — boards with bevelled or outlined squares split each
    square's run a few pixels off, which exact edge-to-edge spacing
    would reject. Returns (x_start, cell_width, square_count) for each."""
    sig = [r for r in _row_runs(row) if r[1] >= 8]
    centers = [(r[0] + r[1] / 2.0, r) for r in sig]
    found = []
    i = 0
    while i < len(centers) - 1:
        (ca, a), (cb, b) = centers[i], centers[i + 1]
        cell = cb - ca
        if 18 <= cell <= 330 and abs(a[2] - b[2]) >= 12 and a[1] >= cell * 0.55 and b[1] >= cell * 0.55:
            tol = max(4.0, cell * 0.1)
            count, j, total = 2, i + 1, cell
            while j + 1 < len(centers):
                (cp, prev), (cn, nxt) = centers[j], centers[j + 1]
                expect = a if count % 2 == 0 else b
                avg = total / (count - 1)
                if (abs((cn - cp) - avg) <= tol and abs(nxt[2] - expect[2]) <= 12 and nxt[1] >= avg * 0.55):
                    total += cn - cp
                    count += 1
                    j += 1
                else:
                    break
            if count >= 6:
                cell = total / (count - 1)
                found.append((int(round(ca - cell / 2)), int(round(cell)), count))
                i = j
                continue
        i += 1
    return found


def find_board_on_screen(screen_img):
    """Look over a whole screenshot for a chessboard — at any point in a
    game. Returns its (left, top, right, bottom) in that image's
    coordinates, plus a guess of whether white is at the bottom, or
    (None, None) if no board is found."""
    gray = screen_img.convert("L")
    w, h = gray.size
    hits = []
    for y in range(0, h, 4):
        row = _pixels(gray.crop((0, y, w, y + 1)))
        for x0, cell, count in _checker_sequences(row):
            hits.append((y, x0, cell, count))
    if not hits:
        return None, None

    # Group hits that belong to the same grid (same cell size, aligned
    # columns) and try the best-supported groups first.
    groups = []
    for y, x0, cell, count in hits:
        for g in groups:
            if abs(g["cell"] - cell) <= 3 and min(abs((x0 - g["x0"]) % cell), cell - abs((x0 - g["x0"]) % cell)) <= 4:
                g["rows"].append((y, x0, count))
                break
        else:
            groups.append({"cell": cell, "x0": x0, "rows": [(y, x0, count)]})
    groups.sort(key=lambda g: len(g["rows"]), reverse=True)

    for g in groups[:4]:
        # Mid-game, the clean rows are the thin bands along the edges of
        # each rank (pieces stand in the middle), so try several rows
        # spread across the group rather than only the median one.
        rows = sorted(g["rows"])
        step = max(1, len(rows) // 10)
        tried = set()
        for y, x0, count in rows[len(rows) // 2::step] + rows[:len(rows) // 2][::-step]:
            click_x = int(x0 + g["cell"] * (count // 2 + 0.5))
            bbox = detect_board_bbox(gray, click_x, y, cell_hint=g["cell"])
            if bbox is None or bbox in tried:
                continue
            tried.add(bbox)
            frame = frame_from_image(screen_img.crop(bbox))
            ok, white_bottom = looks_like_start_position(frame)
            if ok:
                return bbox, white_bottom
            if looks_like_board(frame):
                return bbox, bottom_side_guess(frame)
    return None, None


def virtual_screen_origin():
    """Top-left of the whole desktop (it can be negative with a monitor to
    the left of/above the main one). Screenshots of all monitors start there."""
    if sys.platform == "win32":
        try:
            import ctypes
            return ctypes.windll.user32.GetSystemMetrics(76), ctypes.windll.user32.GetSystemMetrics(77)
        except Exception:
            pass
    return 0, 0


def virtual_screen_bounds(root):
    """(left, top, right, bottom) of the whole desktop across all monitors."""
    if sys.platform == "win32":
        try:
            import ctypes
            gsm = ctypes.windll.user32.GetSystemMetrics
            x, y = gsm(76), gsm(77)
            return x, y, x + gsm(78), y + gsm(79)
        except Exception:
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def auto_find_board():
    """Screenshot the whole desktop and look for the board.
    Returns ((left, top, right, bottom) in desktop coordinates, white_bottom)."""
    img = grab_screen()
    bbox, white_bottom = find_board_on_screen(img)
    if bbox is None:
        return None, None
    ox, oy = virtual_screen_origin()
    l, t, r, b = bbox
    return (l + ox, t + oy, r + ox, b + oy), white_bottom


# ----------------------------------------------------------------------
# Working out what happened on the board between two screenshots
# ----------------------------------------------------------------------

def content_diff_mask(a, b):
    """Bitmask of squares whose contents differ between two positions."""
    mask = 0
    for color in (chess.WHITE, chess.BLACK):
        for pt in chess.PIECE_TYPES:
            mask |= a.pieces_mask(pt, color) ^ b.pieces_mask(pt, color)
    return mask


def square_to_screen_index(square, human_plays_white):
    file, rank = chess.square_file(square), chess.square_rank(square)
    col, row = (file, 7 - rank) if human_plays_white else (7 - file, rank)
    return row * 8 + col


def find_transition(board, changed, observed, strength):
    """Explain a change on screen in terms of the game.

    board:    the position the app currently believes is on screen
    changed:  bitmask of squares that look different from the last
              confirmed screenshot
    observed: bitmask of squares that look occupied right now
    strength: {square: how strongly it changed}

    Tries every plausible new position — one move forward, two moves
    forward (a move plus an instant bot reply), undoing any number of
    moves, and undoing then playing something else — and keeps those
    whose occupied squares match the screen exactly and whose changed
    squares really did change on screen. Picks the simplest explanation.
    Returns ("forward", [moves]) or ("undo", count), or None if nothing
    (or more than one genuinely different thing) fits."""
    found = []  # (cost, prefer_rank, kind, data, target_board)

    def consider(cost, kind, data, target, prefer=0):
        d = content_diff_mask(board, target)
        if d == 0 or (d & ~changed):
            return
        mismatch = chess.popcount(target.occupied ^ observed)
        found.append((mismatch, cost, prefer, kind, data, target, d))

    legal = list(board.legal_moves)
    for mv in legal:
        t = board.copy(stack=False)
        t.push(mv)
        consider(1, "forward", [mv], t, prefer=1 if mv.promotion not in (None, chess.QUEEN) else 0)

    undone = board.copy()
    for k in range(1, len(board.move_stack) + 1):
        undone.pop()
        consider(k, "undo", k, undone.copy(stack=False))
        if k <= 2:  # takeback, then a different move straight away
            for mv in list(undone.legal_moves):
                t = undone.copy(stack=False)
                t.push(mv)
                consider(k + 1, "undo_then", (k, mv), t)

    if not any(f[0] == 0 and f[1] <= 2 for f in found):
        for m1 in legal:  # a move plus an instant reply
            t1 = board.copy(stack=False)
            t1.push(m1)
            for m2 in list(t1.legal_moves):
                t2 = t1.copy(stack=False)
                t2.push(m2)
                consider(2, "forward", [m1, m2], t2)

    exact = [f for f in found if f[0] == 0]
    if not exact:
        # Tolerate one misread square, but only for a single unambiguous move.
        near = [f for f in found if f[0] == 1 and f[1] == 1 and f[3] == "forward"]
        exact = near if len(near) == 1 else []
    if not exact:
        return None

    best_cost = min(f[1] for f in exact)
    pool = [f for f in exact if f[1] == best_cost]
    min_prefer = min(f[2] for f in pool)
    pool = [f for f in pool if f[2] == min_prefer]
    placements = {(f[5].board_fen(), f[5].turn) for f in pool}
    if len(placements) > 1:
        # Genuinely different positions fit: go with the one whose squares
        # changed most strongly, but only if it's clearly ahead.
        def score(f):
            return min(strength[s] for s in chess.SquareSet(f[6]))
        pool.sort(key=score, reverse=True)
        if score(pool[0]) <= 1.4 * score(pool[1]):
            return None
        pool = [pool[0]]
    # Same resulting position either way: prefer the explanation that
    # keeps the app's move history in step with the site's (an undo).
    pool.sort(key=lambda f: 0 if f[3] in ("undo", "undo_then") else 1)
    _, _, _, kind, data, _, _ = pool[0]
    return kind, data


# ----------------------------------------------------------------------
# Calibration: full-screen click catcher
# ----------------------------------------------------------------------

class Calibrator:
    def __init__(self, root, on_done):
        self.root = root
        self.on_done = on_done
        self.points = []

        self.win = tk.Toplevel(root)
        self.win.attributes("-fullscreen", True)
        self.win.attributes("-alpha", 0.25)
        self.win.configure(bg="black")
        self.win.attributes("-topmost", True)
        self.label = tk.Label(self.win, text="", font=("Arial", 22, "bold"),
                               fg="yellow", bg="black")
        self.label.pack(pady=40)
        self._update_label()
        self.win.bind("<Button-1>", self.on_click)
        self.win.bind("<Escape>", lambda e: self.win.destroy())

    def _update_label(self):
        msgs = [
            "Click the TOP-LEFT corner of the board (press Esc to cancel)",
            "Now click the BOTTOM-RIGHT corner of the board",
        ]
        self.label.config(text=msgs[len(self.points)])

    def on_click(self, event):
        self.points.append((event.x_root, event.y_root))
        if len(self.points) == 1:
            self._update_label()
        else:
            self.win.destroy()
            (x1, y1), (x2, y2) = self.points
            bbox = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
            self.on_done(bbox)


class AutoCalibrator:
    """Finding the board, easiest way first:
      1. Search the whole screen automatically — no clicking at all.
      2. If that fails: click any empty square in the middle of the board.
      3. If that fails too: click the board's two corners (always works).
    Whatever is found is shown as an outline to confirm before it's used."""

    def __init__(self, root, board_overlay, on_done, auto_first=True):
        self.root = root
        self.board_overlay = board_overlay
        self.on_done = on_done
        self.confirm_win = None
        self.win = None
        if auto_first:
            self._start_auto()
        else:
            self._start_click_mode()

    def _set_panel_visible(self, visible):
        # The panel itself could be sitting over part of the board in the screenshot.
        try:
            self.root.attributes("-alpha", 1.0 if visible else 0.0)
        except tk.TclError:
            pass

    def _start_auto(self):
        self._set_panel_visible(False)

        def work():
            try:
                bbox, white_bottom = auto_find_board()
            except Exception:
                import traceback
                log("auto-find error:\n" + traceback.format_exc())
                bbox, white_bottom = None, None
            self.root.after(0, lambda: self._auto_done(bbox, white_bottom))
        self.root.after(200, lambda: threading.Thread(target=work, daemon=True).start())

    def _auto_done(self, bbox, white_bottom):
        self._set_panel_visible(True)
        log(f"auto-find result: {bbox}, white at bottom: {white_bottom}")
        if bbox:
            self._confirm(bbox, white_bottom, found_automatically=True)
        else:
            self._start_click_mode()

    def _start_click_mode(self):
        self.win = tk.Toplevel(self.root)
        self.win.attributes("-fullscreen", True)
        self.win.attributes("-alpha", 0.25)
        self.win.configure(bg="black")
        self.win.attributes("-topmost", True)
        tk.Label(self.win, text="I couldn't spot the board by myself.\n\n"
                                 "Click any EMPTY square on the board.\n\n"
                                 "(Press Esc to click the corners manually instead)",
                 font=("Arial", 20, "bold"), fg="yellow", bg="black",
                 wraplength=900, justify="center").pack(pady=80)
        self.win.bind("<Button-1>", self.on_click)
        self.win.bind("<Escape>", lambda e: self.fallback_to_manual())

    def on_click(self, event):
        click_x, click_y = event.x_root, event.y_root
        self.win.destroy()
        # Give the dimmed overlay a moment to actually disappear from the
        # screen before grabbing a screenshot of what's underneath it.
        self.root.after(150, lambda: self._detect(click_x, click_y))

    def _detect(self, click_x, click_y):
        margin = 700
        vx0, vy0, vx1, vy1 = virtual_screen_bounds(self.root)
        x0, y0 = max(vx0, click_x - margin), max(vy0, click_y - margin)
        x1, y1 = min(vx1, click_x + margin), min(vy1, click_y + margin)
        try:
            img = grab_screen((x0, y0, x1, y1))
        except Exception:
            self.fallback_to_manual(auto_failed=True)
            return

        # look for a whole board around the click first (works at any move);
        # the older click-based detector is the backup
        result = None
        found, _ = find_board_on_screen(img)
        if found and found[0] <= click_x - x0 <= found[2] and found[1] <= click_y - y0 <= found[3]:
            result = found
        if result is None:
            result = detect_board_bbox_near(img.convert("L"), click_x - x0, click_y - y0)
        if result is None:
            self.fallback_to_manual(auto_failed=True)
            return

        l, t, r, b = result
        self._confirm((x0 + l, y0 + t, x0 + r, y0 + b))

    def _confirm(self, bbox, white_bottom=None, found_automatically=False):
        self.board_overlay.preview_outline(bbox)
        self._accepted_white_bottom = white_bottom

        self.confirm_win = tk.Toplevel(self.root)
        self.confirm_win.title("Does this match?")
        self.confirm_win.attributes("-topmost", True)
        self.confirm_win.configure(bg=THEME["panel"])
        screen_w = self.root.winfo_screenwidth()
        self.confirm_win.geometry(f"+{max(0, screen_w // 2 - 220)}+60")

        question = "Does the blue outline line up with your chessboard?"
        if found_automatically:
            question = "❄ Found your chessboard! Does the blue outline line up with it?"
            if white_bottom is not None:
                question += f"\n(Looks like you're playing {'White' if white_bottom else 'Black'}.)"
        tk.Label(self.confirm_win, text=question,
                 font=("Arial", 12, "bold"), bg=THEME["panel"], fg=THEME["text"],
                 wraplength=420, justify="center", padx=16, pady=14).pack()
        btns = tk.Frame(self.confirm_win, bg=THEME["panel"])
        btns.pack(pady=(0, 14))
        tk.Button(btns, text="✅ Yes, that's it!", font=("Arial", 11, "bold"),
                  bg=THEME["good"], command=self._accept).grid(row=0, column=0, padx=8)
        reject = self._reject_auto if found_automatically else (lambda: self.fallback_to_manual(bbox=bbox))
        tk.Button(btns, text="❌ No", font=("Arial", 11),
                  bg=THEME["btn"], fg=THEME["text"], command=reject).grid(row=0, column=1, padx=8)
        self._accepted_bbox = bbox

    def _accept(self):
        if self.confirm_win:
            self.confirm_win.destroy()
        if getattr(self, "_accepted_white_bottom", None) is None:
            self.on_done(self._accepted_bbox)
        else:
            self.on_done(self._accepted_bbox, self._accepted_white_bottom)

    def _reject_auto(self):
        if self.confirm_win:
            self.confirm_win.destroy()
            self.confirm_win = None
        self.board_overlay.hide()
        self._start_click_mode()

    def fallback_to_manual(self, auto_failed=False, bbox=None):
        try:
            self.win.destroy()
        except Exception:
            pass
        if self.confirm_win:
            try:
                self.confirm_win.destroy()
            except Exception:
                pass
        self.board_overlay.hide()
        if auto_failed:
            messagebox.showinfo("Couldn't auto-detect",
                                 "I couldn't automatically find the board edges from that click.\n\n"
                                 "Let's do it manually instead — click the board's TOP-LEFT corner, "
                                 "then its BOTTOM-RIGHT corner.")
        Calibrator(self.root, self.on_done)


# ----------------------------------------------------------------------
# Look & feel — a chess-board-inspired dark theme for the hint panel
# ----------------------------------------------------------------------

THEME = {
    "bg":        "#0b1526",   # deep winter-night navy
    "panel":     "#122440",   # card background
    "panel2":    "#16304f",   # settings panel background
    "border":    "#2b4f7a",   # frosty card edges
    "gold":      "#7fd8ff",   # ice-blue accent (calibration outline, highlights)
    "accent":    "#7fd8ff",
    "text":      "#eaf6ff",   # snow-white main text
    "muted":     "#9db7d3",   # secondary text
    "good":      "#7ff0c0",   # success / streak color
    "btn":       "#1c3a5f",
    "btn_hover": "#2a5384",
    "hint_from": "#59d98c",
    "hint_to":   "#f0b94d",
    "sky_top":   "#050c1a",   # header night-sky gradient
    "sky_bottom":"#1b4170",
    "snow":      "#f2f9ff",
}

FONT_SIZES = {"Small": 8, "Medium": 9, "Large": 11}
PANEL_WIDTH = 330  # the hint panel is kept narrow so it doesn't crowd the screen


class ScreenMouse:
    """Moves the real mouse to play a move on the website ("Play it for me").
    Windows only. Coordinates are desktop pixels, the same ones the board box
    uses (the app is DPI-aware, so they match the screen exactly)."""

    def __init__(self):
        self.user32 = None
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                self.ctypes, self.wintypes = ctypes, wintypes
                self.user32 = ctypes.windll.user32
            except Exception as e:
                log(f"mouse unavailable: {e!r}")

    def available(self):
        return self.user32 is not None

    def _button(self, down):
        MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
        self.user32.mouse_event(MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

    def _move(self, x, y):
        self.user32.SetCursorPos(int(round(x)), int(round(y)))
        self.user32.mouse_event(0x0001, 0, 0, 0, 0)   # a zero-size move, so the page sees the pointer arrive

    def position(self):
        pt = self.wintypes.POINT()
        self.user32.GetCursorPos(self.ctypes.byref(pt))
        return pt.x, pt.y

    def drag(self, a, b):
        """Pick the piece up at a and drop it at b, sliding like a person would."""
        self._move(*a); time.sleep(0.05)
        self._button(True); time.sleep(0.06)
        steps = 12
        for i in range(1, steps + 1):
            self._move(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
            time.sleep(0.012)
        time.sleep(0.04)
        self._button(False)

    def click(self, p):
        self._move(*p); time.sleep(0.04)
        self._button(True); time.sleep(0.05); self._button(False)


MOUSE = ScreenMouse()


# ----------------------------------------------------------------------
# On-board highlight overlay (transparent, click-through on Windows)
# ----------------------------------------------------------------------

def _win32_overlay_setup(win):
    """Windows-only settings for the on-board overlay window:
      - click-through (WS_EX_TRANSPARENT): every click on the overlay goes
        straight to the website underneath, including clicks right on an
        arrow or number badge. Without this, only the fully see-through
        parts let clicks through — and the arrows sit exactly on the
        squares you need to click.
      - excluded from screenshots (WDA_EXCLUDEFROMCAPTURE, Windows 10
        2004+): the app finds moves by screenshotting the board, and
        without this those screenshots include the app's own arrows.
      - no taskbar entry, never takes keyboard focus.
    Returns which of these took effect, for the diagnostics log."""
    result = {"click_through": False, "hidden_from_capture": False}
    if sys.platform != "win32":
        return result
    try:
        import ctypes
        user32 = ctypes.windll.user32
        win.update_idletasks()
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
        WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        result["click_through"] = bool(user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT)
        WDA_EXCLUDEFROMCAPTURE = 0x00000011
        result["hidden_from_capture"] = bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception as e:
        log(f"overlay window setup error: {e!r}")
    return result


class BoardOverlay:
    TRANSPARENT = "magenta"
    # 1st, 2nd, 3rd choice. The panel's move list uses the same colors so
    # the numbered text and the arrows on the board visibly match.
    RANK_COLORS = ["#ffffff", "#cfd2d6", "#8d9196"]   # best: white, then silver, then steel
    STROKE = "#0a0a0a"  # black edge, so the arrows stay readable on any board colors
    SHADOW = "#1c1c1c"  # solid soft-black drop shadow (the overlay can't do see-through)

    def __init__(self, root):
        self.root = root
        self.win = None
        self.canvas = None
        self.bbox = None
        self.drawn_squares = set()
        self.out_of_the_way = False
        self.animate = lambda: True
        self.on_change = None  # called with the set of squares whose look may have just changed
        self.win32 = {"click_through": False, "hidden_from_capture": False}

    def show(self, bbox):
        self.bbox = bbox
        x1, y1, x2, y2 = bbox
        if self.win:
            self.win.destroy()
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        self.win.geometry(f"{x2 - x1}x{y2 - y1}+{x1}+{y1}")
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-transparentcolor", self.TRANSPARENT)
        except tk.TclError:
            pass  # not supported on this platform; overlay will just be opaque
        self.canvas = tk.Canvas(self.win, width=x2 - x1, height=y2 - y1,
                                 bg=self.TRANSPARENT, highlightthickness=0)
        self.canvas.pack()
        self.win32 = _win32_overlay_setup(self.win)
        log(f"overlay shown at {bbox}: {self.win32}")
        self.drawn_squares = set()

    def preview_outline(self, bbox):
        """Draw a border + grid lines over the detected area, so the person
        can see at a glance whether it actually lines up with their board —
        used only during auto-calibration's confirmation step."""
        self.show(bbox)
        x1, y1, x2, y2 = bbox
        w, h = x2 - x1, y2 - y1
        self.canvas.create_rectangle(2, 2, w - 2, h - 2, outline=THEME["gold"], width=4)
        for i in range(1, 8):
            self.canvas.create_line(i * w / 8, 0, i * w / 8, h, fill=THEME["gold"], width=1)
            self.canvas.create_line(0, i * h / 8, w, i * h / 8, fill=THEME["gold"], width=1)

    # --- geometry helpers ---

    def _cell(self):
        x1, y1, x2, y2 = self.bbox
        return (x2 - x1) / 8, (y2 - y1) / 8

    def _col_row(self, square, hpw):
        file, rank = chess.square_file(square), chess.square_rank(square)
        return (file, 7 - rank) if hpw else (7 - file, rank)

    def _center(self, square, hpw):
        cw, ch = self._cell()
        col, row = self._col_row(square, hpw)
        return col * cw + cw / 2, row * ch + ch / 2

    def _square_at(self, x, y, hpw):
        cw, ch = self._cell()
        col, row = int(x // cw), int(y // ch)
        if not (0 <= col < 8 and 0 <= row < 8):
            return None
        return chess.square(col, 7 - row) if hpw else chess.square(7 - col, row)

    def _arrow_path(self, move, hpw):
        """Center of the start square to just short of the destination's
        center. Knight moves bend into an L along the two legs, the way
        chess sites draw them, instead of cutting across other squares."""
        cw, ch = self._cell()
        fx, fy = self._center(move.from_square, hpw)
        tx, ty = self._center(move.to_square, hpw)
        fc, fr = self._col_row(move.from_square, hpw)
        tc, tr = self._col_row(move.to_square, hpw)
        points = [(fx, fy)]
        if sorted((abs(tc - fc), abs(tr - fr))) == [1, 2]:
            points.append((tx, fy) if abs(tc - fc) == 2 else (fx, ty))
        px, py = points[-1]
        dx, dy = tx - px, ty - py
        dist = max((dx * dx + dy * dy) ** 0.5, 1.0)
        shorten = min(min(cw, ch) * 0.16, dist * 0.4)
        points.append((tx - dx / dist * shorten, ty - dy / dist * shorten))
        return points

    def _squares_under(self, points, half_width, hpw):
        """Every square the drawn line could have touched, sampled along the
        path with a margin either side for the line's thickness."""
        cw, ch = self._cell()
        step = min(cw, ch) / 6
        touched = set()
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            n = max(1, int(max(abs(bx - ax), abs(by - ay)) / step))
            for k in range(n + 1):
                x, y = ax + (bx - ax) * k / n, ay + (by - ay) * k / n
                for ox, oy in ((0, 0), (half_width, 0), (-half_width, 0), (0, half_width), (0, -half_width)):
                    sq = self._square_at(x + ox, y + oy, hpw)
                    if sq is not None:
                        touched.add(sq)
        return touched

    # --- drawing ---

    def show_moves(self, ranked_moves, human_plays_white: bool):
        """ranked_moves: up to 3 (move, explanation) pairs, best first.
        Monochrome style: crisp white / silver / steel arrows with a black
        edge and a soft drop shadow, a notched arrowhead, a selection ring
        on the piece to move and corner brackets on its target (best move),
        and a numbered badge on each destination: a diamond for the best
        move, discs for the others. The best move is drawn last, on top."""
        if not self.canvas or not self.bbox:
            return
        hpw = human_plays_white
        old = self.drawn_squares
        cv = self.canvas
        cv.delete("all")
        cw, ch = self._cell()
        c = min(cw, ch)
        new = set()
        badges_used = {}  # destination square -> how many badges already placed there
        ink, shadow = self.STROKE, self.SHADOW
        self._pulse = None

        def line(points, **kw):
            flat = [v for pt in points for v in pt]
            return cv.create_line(*flat, capstyle=tk.ROUND, joinstyle=tk.ROUND, **kw)

        for i, (move, _) in reversed(list(enumerate(ranked_moves[:3]))):
            color = self.RANK_COLORS[i]
            best = i == 0
            width = c * (0.12 if best else 0.085)
            path = self._arrow_path(move, hpw)
            # arrowhead geometry along the last leg
            (px, py), (tx, ty) = path[-2], path[-1]
            dist = max(math.hypot(tx - px, ty - py), 1.0)
            ux, uy = (tx - px) / dist, (ty - py) / dist
            nx, ny = -uy, ux
            head_len = c * (0.44 if best else 0.36)
            head_w = c * (0.25 if best else 0.2)
            shaft = path[:-1] + [(tx - ux * head_len * 0.7, ty - uy * head_len * 0.7)]
            head = [(tx, ty),
                    (tx - ux * head_len + nx * head_w, ty - uy * head_len + ny * head_w),
                    (tx - ux * head_len * 0.66, ty - uy * head_len * 0.66),
                    (tx - ux * head_len - nx * head_w, ty - uy * head_len - ny * head_w)]
            off = max(2.0, c * 0.03)
            shifted = [(x + off * 0.6, y + off) for x, y in shaft]
            # shadow, black edge, then the body
            line(shifted, fill=shadow, width=width + 6, tags=("shaft", "shadow"))
            line(shaft, fill=ink, width=width + 5, tags=("shaft",))
            line(shaft, fill=color, width=width, tags=("shaft",))
            cv.create_polygon(*[v for x, y in head for v in (x + off * 0.6, y + off)], fill=shadow, outline=shadow,
                              width=4, joinstyle=tk.ROUND, tags=("pop", "head"))
            cv.create_polygon(*[v for pt in head for v in pt], fill=color, outline=ink, width=3,
                              joinstyle=tk.ROUND, tags=("pop", "head"))

            fx, fy = self._center(move.from_square, hpw)
            col, row = self._col_row(move.to_square, hpw)
            x0, y0 = col * cw, row * ch
            if best:
                # a selection ring around the piece that moves…
                r = c * 0.44
                cv.create_oval(fx - r, fy - r, fx + r, fy + r, outline=ink, width=max(4, c * 0.05) + 3, tags=("pop",))
                cv.create_oval(fx - r, fy - r, fx + r, fy + r, outline=color, width=max(2, c * 0.03), tags=("pop",))
                # …and viewfinder brackets on its target square
                m, L = c * 0.07, c * 0.24
                bw = max(3, c * 0.045)
                for (ax, ay, sx, sy) in ((x0 + m, y0 + m, 1, 1), (x0 + cw - m, y0 + m, -1, 1),
                                         (x0 + m, y0 + ch - m, 1, -1), (x0 + cw - m, y0 + ch - m, -1, -1)):
                    pts = [(ax, ay + sy * L), (ax, ay), (ax + sx * L, ay)]
                    line(pts, fill=ink, width=bw + 4, tags=("pop",))
                    line(pts, fill=color, width=bw, tags=("pop",))
                self._pulse = (x0 + cw / 2, y0 + ch / 2, c)

            # Number badge tucked into a corner of the destination square
            corner = badges_used.get(move.to_square, 0)
            badges_used[move.to_square] = corner + 1
            bx_frac, by_frac = [(0.80, 0.20), (0.20, 0.20), (0.20, 0.80)][min(corner, 2)]
            bx, by = x0 + cw * bx_frac, y0 + ch * by_frac
            r = c * (0.17 if best else 0.14)
            if best:
                k = r * 1.32
                cv.create_polygon(bx + off * 0.6, by - k + off, bx + k + off * 0.6, by + off, bx + off * 0.6, by + k + off,
                                  bx - k + off * 0.6, by + off, fill=shadow, outline=shadow, tags=("pop", "badge"))
                cv.create_polygon(bx, by - k, bx + k, by, bx, by + k, bx - k, by, fill=color, outline=ink, width=3,
                                  joinstyle=tk.ROUND, tags=("pop", "badge"))
                cv.create_polygon(bx, by - k * 0.72, bx + k * 0.72, by, bx, by + k * 0.72, bx - k * 0.72, by,
                                  fill="", outline=ink, width=1, tags=("pop", "badge"))
            else:
                cv.create_oval(bx - r + off * 0.6, by - r + off, bx + r + off * 0.6, by + r + off, fill=shadow, outline="", tags=("pop", "badge"))
                cv.create_oval(bx - r, by - r, bx + r, by + r, fill=color, outline=ink, width=3, tags=("pop", "badge"))
            cv.create_text(bx, by + 0.5, text=str(i + 1), fill=ink,
                           font=("Segoe UI Black", -max(10, int(r * (1.25 if best else 1.3))), "bold"), tags=("pop", "badge"))

            new |= self._squares_under(path, width / 2 + head_w + 6, hpw)
            new.add(move.to_square)
            new.add(move.from_square)
            # the ring and badge can spill a little into neighbouring squares
            for sq in (move.from_square, move.to_square):
                f0, r0 = chess.square_file(sq), chess.square_rank(sq)
                for df in (-1, 0, 1):
                    for dr in (-1, 0, 1):
                        if 0 <= f0 + df < 8 and 0 <= r0 + dr < 8:
                            new.add(chess.square(f0 + df, r0 + dr))

        # arrowheads above every line (so a later arrow never chops one),
        # and the number badges above everything
        cv.tag_raise("head")
        cv.tag_raise("badge")
        self.drawn_squares = new
        if self.on_change:
            self.on_change(old | new)
        if self.win32.get("hidden_from_capture") and self.animate():
            self._draw_in()

    def _draw_in(self):
        """Arrows grow from their start square to the target, then the heads,
        rings, brackets and badges snap in and a ring pulses out from the best
        move's target (~0.6 s). Only used when Windows hides this overlay from
        the app's own screenshots — otherwise moving arrows would look to the
        app like pieces moving."""
        c = self.canvas
        lines = [(it, c.coords(it)) for it in c.find_withtag("shaft")]
        others = list(c.find_withtag("pop"))
        for it in others:
            c.itemconfigure(it, state="hidden")
        start = time.time()
        pulse = getattr(self, "_pulse", None)

        def grow(p):
            k = _ease_out(p)
            for it, pts in lines:
                xs, ys = pts[0::2], pts[1::2]
                seg = [(xs[j], ys[j], xs[j + 1], ys[j + 1]) for j in range(len(xs) - 1)]
                total = sum(math.hypot(b - a, d - cc) for a, cc, b, d in seg) or 1.0
                want, out = total * k, [xs[0], ys[0]]
                for a, cc, b, d in seg:
                    L = math.hypot(b - a, d - cc)
                    if want >= L:
                        out += [b, d]
                        want -= L
                    else:
                        f = want / L if L else 0
                        out += [a + (b - a) * f, cc + (d - cc) * f]
                        break
                if len(out) == 2:
                    out += [xs[0] + 0.1, ys[0]]
                c.coords(it, *out)

        def frame():
            t = time.time() - start
            try:
                grow(min(1.0, t / 0.26))
                if t >= 0.26 and others:
                    for it in others:
                        c.itemconfigure(it, state="normal")
                    others.clear()
                c.delete("pulse")
                if pulse and t >= 0.26:
                    q = min(1.0, (t - 0.26) / 0.38)
                    if q < 1.0:
                        x, y, cell = pulse
                        r = cell * (0.35 + 0.55 * _ease_out(q))
                        w = max(1, (1 - q) * cell * 0.08)
                        c.create_oval(x - r, y - r, x + r, y + r, outline=self.STROKE, width=w + 3, tags="pulse")
                        c.create_oval(x - r, y - r, x + r, y + r, outline=self.RANK_COLORS[0], width=w, tags="pulse")
                        c.tag_lower("pulse")
            except tk.TclError:
                return
            if t < 0.66:
                c.after(16, frame)
            else:
                try:
                    c.delete("pulse")
                    for it in others:
                        c.itemconfigure(it, state="normal")
                except tk.TclError:
                    pass
        frame()

    def set_out_of_the_way(self, out):
        """Move the overlay off-screen (or back) so one screenshot can be
        taken without it. Moving it, rather than hiding it, keeps Windows
        from shifting keyboard focus away from the browser. Main thread only."""
        if not self.win or not self.bbox:
            return
        x1, y1, x2, y2 = self.bbox
        self.win.geometry(f"+{-30000}+{-30000}" if out else f"+{x1}+{y1}")
        self.win.update_idletasks()
        self.out_of_the_way = out

    def clear(self):
        if self.canvas:
            self.canvas.delete("all")
        old, self.drawn_squares = self.drawn_squares, set()
        if old and self.on_change:
            self.on_change(old)

    def hide(self):
        if self.win:
            self.win.destroy()
            self.win = None
        old, self.drawn_squares = self.drawn_squares, set()
        if old and self.on_change:
            self.on_change(old)


# ----------------------------------------------------------------------
# Animated snowy header for the panel
# ----------------------------------------------------------------------

def _mix(c1, c2, t):
    """Blend two #rrggbb colors; t=0 gives c1, t=1 gives c2."""
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def _ease_out(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def _ease_back(t):
    """Ease out with a little overshoot (things 'pop' into place)."""
    t = max(0.0, min(1.0, t))
    c = 1.9
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


AURORA = ("#3ef0c3", "#8a7dff", "#4fc3ff")
TIER_COLORS = {"best": "#7ff0c0", "roll": "#7fd8ff", "blizzard": "#b9a6ff", "king": "#ffe27a", "win": "#ffe27a"}


# ----------------------------------------------------------------------
# Animated winter-night header
# ----------------------------------------------------------------------

class SnowHeader:
    """The panel's header: a winter night sky with northern lights,
    twinkling stars, a glowing moon, falling snow with wind gusts and a
    shimmering title — plus celebrations and a 'thinking' snowflake.

    Lives in the panel only, never over the chessboard: the app watches the
    board through screenshots, and movement there would look like pieces
    changing. Everything is drawn once and then only moved/recolored each
    frame, which keeps it light on the CPU."""

    FRAME_MS = 40  # ~25 frames a second

    def __init__(self, parent, height=64):
        self.height = height
        self.canvas = tk.Canvas(parent, height=height, width=PANEL_WIDTH, highlightthickness=0, bd=0,
                                bg=THEME["sky_top"])
        self.width = 1
        self.enabled = True
        self.t = 0.0
        self._job = None
        self.flakes, self.burst, self.rings, self.stars, self.sparkles = [], [], [], [], []
        self.aurora = []
        self.title_chars = []
        self.banner = None          # dict while a banner is showing
        self.flash_until = 0.0
        self.thinking = False
        self.spinner = None
        self.wind = 0.0
        self.gust = 0.0
        self.next_gust = 3.0
        self.next_shimmer = 2.0
        self.canvas.bind("<Configure>", self._on_resize)

    # --- building the scene ---

    def _on_resize(self, event):
        if event.width == self.width:
            return
        self.width = event.width
        self._build_scene()

    def _sky_at(self, y):
        return _mix(THEME["sky_top"], THEME["sky_bottom"], y / max(1, self.height))

    def _build_scene(self):
        c, w, h = self.canvas, self.width, self.height
        c.delete("all")
        self.flakes, self.burst, self.rings, self.stars, self.sparkles = [], [], [], [], []
        self.aurora, self.title_chars, self.banner = [], [], None

        bands = 24
        for i in range(bands):
            c.create_rectangle(0, h * i / bands, w, h * (i + 1) / bands + 1,
                               fill=self._sky_at(h * (i + 0.5) / bands), outline="", tags="sky")

        rng = random.Random(7)
        for _ in range(max(14, w // 14)):
            x, y = rng.uniform(0, w), rng.uniform(3, h * 0.62)
            r = rng.choice((0.7, 0.9, 1.2))
            item = c.create_oval(x - r, y - r, x + r, y + r, outline="", fill="#ffffff", tags="star")
            self.stars.append([item, rng.uniform(0, math.tau), rng.uniform(1.2, 3.2), self._sky_at(y)])

        # northern lights: soft ribbons (a wide faint line, a mid line and a
        # bright core, all blended toward the sky so they look see-through)
        for k, color in enumerate(AURORA):
            layers = []
            boost = 1.0 if k < 2 else 0.6
            for width, strength in ((18, 0.20 * boost), (9, 0.38 * boost), (3, 0.72 * boost)):
                item = c.create_line(0, 0, 1, 1, width=width, smooth=True, capstyle=tk.ROUND,
                                     fill=_mix(self._sky_at(h * 0.3), color, strength), tags="aurora")
                layers.append(item)
            self.aurora.append((layers, k))

        # moon with a soft glow
        mx, my, mr = w - 26, 18, 8
        for k, (rr, s) in enumerate(((mr + 9, 0.08), (mr + 5, 0.16), (mr + 2, 0.3))):
            c.create_oval(mx - rr, my - rr, mx + rr, my + rr, outline="",
                          fill=_mix(self._sky_at(my), "#dff3ff", s), tags="moonglow")
        c.create_oval(mx - mr, my - mr, mx + mr, my + mr, outline="", fill="#f4fbff", tags="moon")
        c.create_oval(mx - mr + 4, my - mr - 2, mx + mr + 4, my + mr - 2, outline="",
                      fill=_mix(self._sky_at(my), "#dff3ff", 0.3), tags="moon")

        # snow: depth 0 = far (small, dim, slow) ... 1 = close (big, bright, fast)
        for _ in range(max(36, int(w / 6))):
            self._add_flake(random.random(), random.uniform(-h, h))

        # title, one item per character so a shimmer can sweep across it
        self.title_font = tkfont.Font(family="Georgia", size=15, weight="bold")
        title, tx, ty = "♞ Chess Hints", 10, h * 0.40
        for spread, s in ((2, 0.4), (1, 0.65)):
            for dx, dy in ((-spread, 0), (spread, 0), (0, -spread), (0, spread)):
                c.create_text(tx + dx, ty + dy, text=title, font=self.title_font, anchor="w",
                              fill=_mix(THEME["sky_bottom"], THEME["accent"], s), tags="title")
        x = tx
        for ch in title:
            item = c.create_text(x, ty, text=ch, font=self.title_font, anchor="w", fill="#ffffff", tags="title")
            self.title_chars.append((item, x + self.title_font.measure(ch) / 2))
            x += self.title_font.measure(ch)

        # snowdrift with a few twinkling sparkles
        for layer, (base, amp, color) in enumerate(((h - 8, 3, _mix(THEME["snow"], THEME["sky_bottom"], 0.4)),
                                                   (h - 5, 2.5, THEME["snow"]))):
            pts = [0, h]
            for x in range(0, w + 12, 12):
                pts += [x, base - amp * math.sin(x / 37.0 + layer * 1.7) - amp * 0.5 * math.sin(x / 13.0)]
            pts += [w, h]
            c.create_polygon(*pts, fill=color, outline="", smooth=True, tags="drift")
        for _ in range(7):
            x = random.uniform(8, w - 8)
            item = c.create_text(x, h - 4, text="✦", font=("Segoe UI Symbol", 6), fill=THEME["snow"], tags="drift")
            self.sparkles.append([item, random.uniform(0, math.tau)])

        self.spinner = c.create_text(w - 52, 18, text="❄", font=("Segoe UI Symbol", 12, "bold"),
                                     fill=THEME["accent"], state="hidden", tags="spinner")
        self.flash = c.create_rectangle(0, 0, w, h, fill="#ffffff", outline="", stipple="gray25",
                                        state="hidden", tags="flash")
        for tag in ("aurora", "moonglow", "moon", "flake", "title", "drift", "spinner", "flash"):
            c.tag_raise(tag)
        self._apply_enabled()
        self.start()

    def _add_flake(self, depth, y):
        c, w = self.canvas, self.width
        x = random.uniform(-10, w + 10)
        if depth > 0.93:
            item = c.create_text(x, y, text="❄", font=("Segoe UI Symbol", int(7 + depth * 4)),
                                 fill=_mix(THEME["sky_bottom"], THEME["snow"], 0.95), tags="flake")
            crystal = True
        else:
            r = 0.6 + depth * 1.5
            item = c.create_oval(x - r, y - r, x + r, y + r, outline="",
                                 fill=_mix(THEME["sky_bottom"], THEME["snow"], 0.3 + 0.7 * depth), tags="flake")
            crystal = False
        self.flakes.append([item, x, y, 0.25 + depth * 0.9, 3 + depth * 6, 0.6 + random.random() * 1.2,
                            random.uniform(0, math.tau), crystal, depth])

    # --- animation loop ---

    def start(self):
        if self._job is None and self.enabled:
            self._job = self.canvas.after(self.FRAME_MS, self._tick)

    def stop(self):
        if self._job is not None:
            try:
                self.canvas.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def _tick(self):
        self._job = None
        if not self.enabled:
            return
        now = time.time()
        dt = min(0.1, max(0.0, now - getattr(self, "_last_frame", now - self.FRAME_MS / 1000.0)))
        self._last_frame = now
        try:
            self._draw_frame(dt)
        except Exception:
            import traceback
            log("header animation error:\n" + traceback.format_exc())
        if self.enabled:
            self._job = self.canvas.after(self.FRAME_MS, self._tick)

    def _draw_frame(self, dt=None):
        dt = self.FRAME_MS / 1000.0 if dt is None else dt
        self.t += dt
        f = dt / (self.FRAME_MS / 1000.0)   # movement is per 40 ms; scale to the real time passed
        c, w, h, t = self.canvas, self.width, self.height, self.t

        # wind: a gentle sway plus the occasional gust
        if t > self.next_gust:
            self.gust = random.uniform(1.2, 2.4) * random.choice((-1, 1))
            self.next_gust = t + random.uniform(5, 11)
        self.gust *= 0.97 ** f
        self.wind = 0.35 * math.sin(t * 0.25) + self.gust

        ground = h - 6
        for flake in self.flakes:
            item, x, y, speed, sway, sway_speed, phase, crystal, depth = flake
            y += speed * f
            x += self.wind * (0.3 + depth) * f
            if y > ground or x < -14 or x > w + 14:
                y = random.uniform(-14, -4)
                x = random.uniform(-10, w + 10)
            flake[1], flake[2] = x, y
            dx = x + sway * math.sin(t * sway_speed + phase)
            if crystal:
                c.coords(item, dx, y)
            else:
                x1, y1, x2, y2 = c.coords(item)
                r = (x2 - x1) / 2
                c.coords(item, dx - r, y - r, dx + r, y + r)

        for layers, k in self.aurora:
            pts = []
            base = h * (0.18 + 0.12 * k)
            for i in range(17):
                x = -10 + (w + 20) * i / 16
                y = (base + 5 * math.sin(x / 47.0 + t * (0.6 + 0.2 * k) + k * 2)
                     + 3 * math.sin(x / 19.0 - t * (0.9 + 0.3 * k)))
                pts += [x, y]
            for item in layers:
                c.coords(item, *pts)

        self._slow = getattr(self, "_slow", 0) + 1
        if self._slow % 3 == 0:  # stars and sparkles don't need every frame
            for s in self.stars:
                item, phase, speed, sky = s
                c.itemconfigure(item, fill=_mix(sky, "#ffffff", 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * speed + phase))))
            for s in self.sparkles:
                v = 0.5 + 0.5 * math.sin(t * 2.3 + s[1])
                c.itemconfigure(s[0], fill=_mix(THEME["snow"], THEME["accent"], v), state="normal" if v > 0.3 else "hidden")

        # shimmer across the title every few seconds
        if t > self.next_shimmer:
            sweep = (t - self.next_shimmer) / 1.1
            band = -20 + sweep * (self.title_chars[-1][1] + 60) if self.title_chars else 0
            for item, cx in self.title_chars:
                glow = max(0.0, 1 - abs(cx - band) / 18.0)
                c.itemconfigure(item, fill=_mix("#ffffff", THEME["accent"], glow * 0.9))
            if sweep >= 1:
                self.next_shimmer = t + random.uniform(4, 7)
                for item, _ in self.title_chars:
                    c.itemconfigure(item, fill="#ffffff")

        if self.thinking:
            c.itemconfigure(self.spinner, angle=(t * 240) % 360,
                            fill=_mix(THEME["accent"], "#ffffff", 0.5 + 0.5 * math.sin(t * 6)))

        # celebrations
        alive = []
        for p in self.burst:
            item, x, y, vx, vy, life, spin, angle = p
            vx *= 0.95 ** f
            vy = vy * 0.95 ** f + 0.11 * f
            life -= dt
            if life <= 0 or y > ground:
                c.delete(item)
                continue
            c.move(item, vx * f, vy * f)
            p[1:] = [x + vx * f, y + vy * f, vx, vy, life, spin, angle + spin * f]
            if spin:
                c.itemconfigure(item, angle=p[7] % 360)
            alive.append(p)
        self.burst = alive
        rings = []
        for r in self.rings:
            item, cx, cy, age, color = r
            age += dt
            if age > 0.6:
                c.delete(item)
                continue
            rad = 6 + 90 * _ease_out(age / 0.6)
            c.coords(item, cx - rad, cy - rad * 0.6, cx + rad, cy + rad * 0.6)
            c.itemconfigure(item, outline=_mix(color, self._sky_at(cy), age / 0.6), width=max(1, 4 - age * 6))
            r[3] = age
            rings.append(r)
        self.rings = rings
        if self.banner:
            b = self.banner
            age = t - b["start"]
            if age > b["life"]:
                for item in b["items"]:
                    c.delete(item)
                self.banner = None
            else:
                size = max(4, int(b["size"] * _ease_back(age / 0.35)))
                if size != b["shown"]:
                    b["shown"] = size
                    for item in b["items"]:
                        c.itemconfigure(item, font=("Segoe UI", size, "bold"))
                pulse = 0.5 + 0.5 * math.sin(age * 10)
                c.itemconfigure(b["items"][-1], fill=_mix(b["color"], "#ffffff", pulse * 0.55))
        if self.flash_until:
            left = self.flash_until - t
            if left <= 0:
                c.itemconfigure(self.flash, state="hidden")
                self.flash_until = 0.0
            else:
                c.itemconfigure(self.flash, state="normal", stipple="gray25" if left > 0.12 else "gray12")

    # --- things the app asks for ---

    def set_thinking(self, on):
        self.thinking = on
        if self.spinner is not None:
            self.canvas.itemconfigure(self.spinner, state="normal" if (on and self.enabled) else "hidden")

    def celebrate(self, message="BEST MOVE!", tier="best", big=False):
        """Shockwave + spinning ice-crystal burst + flash + a banner that pops in."""
        if not self.enabled or self.width <= 1:
            return
        c, w, h = self.canvas, self.width, self.height
        color = TIER_COLORS.get(tier, THEME["good"])
        cx, cy = w * 0.5, h * 0.74
        for k in range(2 if not big else 3):
            item = c.create_oval(cx, cy, cx, cy, outline=color, width=3)
            self.rings.append([item, cx, cy, -0.12 * k, color])
        count = 30 if not big else 60
        for _ in range(count):
            angle = random.uniform(0, math.tau)
            power = random.uniform(1.5, 4.5 if not big else 6.0)
            if random.random() < 0.45:
                item = c.create_text(cx, cy, text=random.choice("❄❅❆✦"), font=("Segoe UI Symbol", random.randint(7, 12)),
                                     fill=random.choice([THEME["snow"], color, THEME["accent"]]))
                spin = random.uniform(-14, 14)
            else:
                r = random.uniform(0.9, 2.0)
                item = c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="",
                                     fill=random.choice([THEME["snow"], color, "#ffffff"]))
                spin = 0
            self.burst.append([item, cx, cy, math.cos(angle) * power, math.sin(angle) * power - 1.2,
                               random.uniform(1.2, 2.4 if not big else 3.2), spin, 0.0])
        if self.banner:
            for item in self.banner["items"]:
                c.delete(item)
        text = f"❄ {message} ❄"
        items = [c.create_text(cx + 1, cy + 2, text=text, font=("Segoe UI", 4, "bold"), fill="#020812"),
                 c.create_text(cx, cy, text=text, font=("Segoe UI", 4, "bold"), fill=color)]
        self.banner = {"items": items, "start": self.t, "life": 2.4 if not big else 4.0,
                       "size": 10 if not big else 12, "shown": 0, "color": color}
        self.flash_until = self.t + 0.22
        c.tag_raise("drift")
        c.tag_raise("flash")
        for item in items:
            c.tag_raise(item)

    def victory(self):
        self.celebrate("VICTORY!", "win", big=True)
        for k, delay in enumerate((700, 1400, 2100)):
            self.canvas.after(delay, lambda: self._extra_burst())

    def _extra_burst(self):
        if not self.enabled or self.width <= 1:
            return
        c, w, h = self.canvas, self.width, self.height
        cx, cy = random.uniform(w * 0.2, w * 0.8), random.uniform(h * 0.2, h * 0.5)
        color = random.choice(list(TIER_COLORS.values()))
        item = c.create_oval(cx, cy, cx, cy, outline=color, width=3)
        self.rings.append([item, cx, cy, 0.0, color])
        for _ in range(24):
            a, p = random.uniform(0, math.tau), random.uniform(1.5, 4.0)
            item = c.create_text(cx, cy, text=random.choice("❄❅✦"), font=("Segoe UI Symbol", random.randint(7, 11)), fill=color)
            self.burst.append([item, cx, cy, math.cos(a) * p, math.sin(a) * p - 1.0, random.uniform(1.0, 2.0),
                               random.uniform(-12, 12), 0.0])

    def set_enabled(self, enabled):
        self.enabled = enabled
        self._apply_enabled()
        if enabled:
            self.start()
        else:
            self.stop()

    def _apply_enabled(self):
        state = "normal" if self.enabled else "hidden"
        for tag in ("flake", "aurora", "star"):
            self.canvas.itemconfigure(tag, state=state)
        if self.spinner is not None:
            self.canvas.itemconfigure(self.spinner, state="normal" if (self.thinking and self.enabled) else "hidden")


# ----------------------------------------------------------------------
# Evaluation bar that glides to each new value
# ----------------------------------------------------------------------

class EvalBar:
    H = 12

    def __init__(self, parent, animated=lambda: True):
        self.canvas = tk.Canvas(parent, height=self.H, width=100, bg=THEME["panel"], highlightthickness=0)
        self.animated = animated
        self.value = 0.5      # share of the bar that is White's, as drawn
        self.target = None
        self.start_value = 0.5
        self.t0 = 0.0
        self._job = None
        self.shine = 0.0
        self.canvas.bind("<Configure>", lambda e: self._draw())

    def set(self, frac_white):
        """frac_white: 0..1, or None for 'no evaluation'."""
        self.target = frac_white
        if frac_white is None:
            self._draw()
            return
        self.start_value, self.t0 = self.value, time.time()
        if not self.animated():
            self.value = frac_white
            self._draw()
            return
        if self._job is None:
            self._job = self.canvas.after(30, self._tick)

    def _tick(self):
        self._job = None
        if self.target is None:
            return
        p = min(1.0, (time.time() - self.t0) / 0.45)
        self.value = self.start_value + (self.target - self.start_value) * _ease_out(p)
        self.shine = p
        self._draw()
        if p < 1.0:
            self._job = self.canvas.after(30, self._tick)

    def _draw(self):
        c = self.canvas
        c.delete("all")
        w = max(c.winfo_width(), 40)
        y, r = self.H / 2, self.H / 2 - 1
        c.create_line(r + 1, y, w - r - 1, y, width=self.H - 2, capstyle=tk.ROUND, fill="#060e1c")
        if self.target is None:
            c.create_line(r + 1, y, w - r - 1, y, width=self.H - 2, capstyle=tk.ROUND, fill=THEME["panel2"])
            return
        split = r + 1 + (w - 2 * r - 2) * self.value
        c.create_line(r + 1, y, max(r + 1.5, split), y, width=self.H - 2, capstyle=tk.ROUND, fill=THEME["snow"])
        c.create_line(r + 3, y - 2, max(r + 3.5, split - 2), y - 2, width=1, fill="#ffffff")  # top gloss
        if 0 < self.shine < 1:  # a glint racing along the snowy side while it moves
            gx = r + 1 + (split - r - 1) * self.shine
            c.create_line(gx - 6, y, gx + 6, y, width=self.H - 4, capstyle=tk.ROUND, fill=_mix(THEME["snow"], THEME["accent"], 0.6))
        for rr, s in ((5, 0.25), (3, 0.6)):
            c.create_oval(split - rr, y - rr, split + rr, y + rr, outline="", fill=_mix(THEME["panel"], THEME["accent"], s))
        c.create_line(split, 1, split, self.H - 1, width=2, fill=THEME["accent"])


# ----------------------------------------------------------------------
# Move list with glowing gem badges that slide in
# ----------------------------------------------------------------------

class MoveList:
    def __init__(self, parent, font_fn, animated=lambda: True):
        self.canvas = tk.Canvas(parent, height=20, width=100, bg=THEME["panel"], highlightthickness=0)
        self.font_fn = font_fn
        self.animated = animated
        self.content = ""
        self.rows = []        # per row: dict(items=[...], final_colors={item: color}, delay)
        self.anim_t = 0.0
        self._job = None
        self.glow = None
        self.canvas.bind("<Configure>", lambda e: self._layout(animate=False) if e.width != self._last_w else None)
        self._last_w = 0

    def set(self, content):
        self.content = content
        self._layout(animate=True)

    def refresh_fonts(self):
        self._layout(animate=False)

    def _layout(self, animate):
        c = self.canvas
        c.delete("all")
        self.rows, self.glow = [], None
        w = max(c.winfo_width(), PANEL_WIDTH - 40)
        self._last_w = c.winfo_width()
        font, bold = self.font_fn(), self.font_fn(bold=True)
        if isinstance(self.content, str):
            if self.content:
                item = c.create_text(2, 2, text=self.content, anchor="nw", width=w - 4, font=font, fill=THEME["muted"])
                c.config(height=c.bbox(item)[3] + 3)
            else:
                c.config(height=4)
            return
        y = 2
        animate = animate and self.animated()
        for n, (i, expl) in enumerate(self.content):
            color = BoardOverlay.RANK_COLORS[i]
            items, finals = [], {}
            text = c.create_text(30, y + 1, text=expl, anchor="nw", width=w - 34, font=font, fill=THEME["text"])
            th = c.bbox(text)[3] - c.bbox(text)[1]
            row_h = max(22, th + 6)
            cy = y + row_h / 2 - 1
            bg = c.create_rectangle(0, y - 1, w, y + row_h - 2, outline="", fill=_mix(THEME["panel"], color, 0.06))
            bar = c.create_rectangle(0, y - 1, 3, y + row_h - 2, outline="", fill=color)
            halo = c.create_oval(5, cy - 11, 27, cy + 11, outline="", fill=_mix(THEME["panel"], color, 0.22))
            gem = c.create_oval(8, cy - 8, 24, cy + 8, outline=_mix(color, "#ffffff", 0.5), width=1, fill=color)
            shine = c.create_oval(11, cy - 6, 17, cy - 2, outline="", fill=_mix(color, "#ffffff", 0.6))
            num = c.create_text(16, cy + 1, text=str(i + 1), font=bold, fill="#0b1526")
            c.tag_lower(bg)
            c.tag_raise(text)
            for it in (bg, bar, halo, gem, shine, num, text):
                finals[it] = (c.itemcget(it, "fill"), c.itemcget(it, "outline") if c.type(it) in ("oval", "rectangle") else None)
                items.append(it)
            if n == 0:
                self.glow = (halo, color)
            self.rows.append({"items": items, "finals": finals, "delay": n * 0.09})
            y += row_h + 2
        c.config(height=y)
        if animate:
            self.anim_start = time.time()
            for row in self.rows:
                for it in row["items"]:
                    c.move(it, 26, 0)
                    self._fade(it, row["finals"][it], 0.0)
            row_offsets = [26.0] * len(self.rows)
            self._offsets = row_offsets
        else:
            self._offsets = [0.0] * len(self.rows)
        if self._job is None:
            self._job = c.after(30, self._tick)

    def _fade(self, item, final, k):
        fill, outline = final
        c = self.canvas
        if fill:
            c.itemconfigure(item, fill=_mix(THEME["panel"], fill, k))
        if outline:
            c.itemconfigure(item, outline=_mix(THEME["panel"], outline, k))

    def _tick(self):
        self._job = None
        c = self.canvas
        self.anim_t = time.time() - getattr(self, "anim_start", 0.0)
        busy = False
        for n, row in enumerate(self.rows):
            if self._offsets[n] > 0:
                p = (self.anim_t - row["delay"]) / 0.28
                if p <= 0:
                    busy = True
                    continue
                target = 26 * (1 - _ease_out(p))
                step = self._offsets[n] - target
                for it in row["items"]:
                    c.move(it, -step, 0)
                    self._fade(it, row["finals"][it], _ease_out(p))
                self._offsets[n] = target if p < 1 else 0.0
                busy = busy or p < 1
        if self.glow and self.animated() and not busy:
            halo, color = self.glow
            v = 0.5 + 0.5 * math.sin(time.time() * 3.2)
            c.itemconfigure(halo, fill=_mix(THEME["panel"], color, 0.14 + 0.22 * v))
        if self.rows and (busy or (self.glow and self.animated())):
            self._job = c.after(30 if busy else 80, self._tick)


# ----------------------------------------------------------------------
# Rounded, glowing buttons
# ----------------------------------------------------------------------

class FrostButton(tk.Canvas):
    def __init__(self, parent, text, command, font_fn, height=26):
        super().__init__(parent, height=height, width=60, bg=THEME["bg"], highlightthickness=0, cursor="hand2")
        self.text, self.command, self.font_fn = text, command, font_fn
        self.hover = 0.0        # 0..1, animated
        self.hover_target = 0.0
        self.ripples = []
        self._job = None
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(1.0))
        self.bind("<Leave>", lambda e: self._set_hover(0.0))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    def config(self, **kw):
        if "text" in kw:
            self.text = kw.pop("text")
            self._draw()
        if kw:
            super().config(**kw)
    configure = config

    def cget(self, key):
        return self.text if key == "text" else super().cget(key)

    def _rounded(self, x0, y0, x1, y1, r, **kw):
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
               x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        return self.create_polygon(*pts, smooth=True, **kw)

    def _draw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), 20), max(self.winfo_height(), 10)
        hv = self.hover
        glow = _mix(THEME["bg"], THEME["accent"], 0.15 + 0.35 * hv)
        self._rounded(0, 0, w - 1, h - 1, 9, fill=glow, outline="")
        base = _mix(THEME["btn"], THEME["btn_hover"], hv)
        self._rounded(1, 1, w - 2, h - 2, 8, fill=base, outline=_mix(THEME["border"], THEME["accent"], 0.25 + 0.6 * hv))
        self._rounded(3, 2, w - 4, h / 2, 6, fill=_mix(base, "#ffffff", 0.07 + 0.05 * hv), outline="")
        for rp in self.ripples:
            x, y, age = rp
            rad = 4 + 60 * _ease_out(age / 0.45)
            self.create_oval(x - rad, y - rad * 0.55, x + rad, y + rad * 0.55, outline="",
                             fill=_mix(base, THEME["accent"], 0.45 * (1 - age / 0.45)))
        self.create_text(w / 2, h / 2 + 1, text=self.text, font=self.font_fn(bold=True),
                         fill=_mix(THEME["text"], "#ffffff", hv))

    def _set_hover(self, v):
        self.hover_target = v
        self._kick()

    def _press(self, e):
        self.ripples.append([e.x, e.y, 0.0])
        self._kick()

    def _release(self, e):
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height() and self.command:
            self.command()

    def _kick(self):
        if self._job is None:
            self._job = self.after(30, self._tick)

    def _tick(self):
        self._job = None
        step = 0.2
        if abs(self.hover - self.hover_target) > 0.01:
            self.hover += step if self.hover_target > self.hover else -step
            self.hover = max(0.0, min(1.0, self.hover))
        for rp in self.ripples:
            rp[2] += 0.03
        self.ripples = [rp for rp in self.ripples if rp[2] < 0.45]
        self._draw()
        if abs(self.hover - self.hover_target) > 0.01 or self.ripples:
            self._job = self.after(30, self._tick)


# ----------------------------------------------------------------------
# Settings controls: toggle switches, pill selectors, a slider
# ----------------------------------------------------------------------

class FrostToggle(tk.Canvas):
    """A sliding on/off switch with its label."""

    def __init__(self, parent, text, variable, command, font_fn, bg):
        super().__init__(parent, height=font_fn()[1] + 12, bg=bg, width=40, highlightthickness=0, cursor="hand2")
        self.text, self.var, self.command, self.font_fn, self.bgc = text, variable, command, font_fn, bg
        self.k = 1.0 if variable.get() else 0.0
        self._job = None
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<ButtonRelease-1>", self._click)
        variable.trace_add("write", lambda *a: self._kick())

    def _click(self, e):
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def _kick(self):
        if self._job is None:
            self._job = self.after(20, self._tick)

    def _tick(self):
        self._job = None
        target = 1.0 if self.var.get() else 0.0
        self.k += max(-0.25, min(0.25, target - self.k))
        self._draw()
        if abs(self.k - target) > 0.01:
            self._job = self.after(20, self._tick)

    def _draw(self):
        self.delete("all")
        h = max(self.winfo_height(), 18)
        cy, tw, th = h / 2, 30, 16
        on = _ease_out(self.k)
        track = _mix("#24385a", THEME["accent"], on * 0.85)
        self.create_line(2 + th / 2, cy, 2 + tw - th / 2, cy, width=th, capstyle=tk.ROUND, fill=track)
        kx = 2 + th / 2 + (tw - th) * on
        self.create_oval(kx - th / 2 - 2, cy - th / 2 - 2, kx + th / 2 + 2, cy + th / 2 + 2, outline="",
                         fill=_mix(self.bgc, THEME["accent"], 0.25 * on))
        self.create_oval(kx - th / 2 + 2, cy - th / 2 + 2, kx + th / 2 - 2, cy + th / 2 - 2, outline="", fill="#f4fbff")
        self.create_text(tw + 10, cy, text=self.text, anchor="w", font=self.font_fn(), fill=THEME["text"])


class FrostChoice(tk.Canvas):
    """A label and a row of pills; the chosen pill glows and the glow
    slides when the choice changes."""

    def __init__(self, parent, text, variable, options, command, font_fn, bg):
        super().__init__(parent, height=font_fn()[1] + 14, bg=bg, width=40, highlightthickness=0, cursor="hand2")
        self.text, self.var, self.options = text, variable, options   # options: [(value, label)]
        self.command, self.font_fn, self.bgc = command, font_fn, bg
        self.pos = None
        self.boxes = []
        self._job = None
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<ButtonRelease-1>", self._click)
        variable.trace_add("write", lambda *a: self._kick())

    def _layout(self):
        f = tkfont.Font(font=self.font_fn())
        x = f.measure(self.text) + 10
        boxes = []
        for value, label in self.options:
            w = f.measure(label) + 16
            boxes.append((value, label, x, x + w))
            x += w + 3
        return boxes

    def _index(self):
        for k, (value, _, _, _) in enumerate(self.boxes):
            if value == self.var.get():
                return k
        return 0

    def _click(self, e):
        for value, label, x0, x1 in self.boxes:
            if x0 <= e.x <= x1:
                self.var.set(value)
                if self.command:
                    self.command()
                return

    def _kick(self):
        if self._job is None:
            self._job = self.after(20, self._tick)

    def _tick(self):
        self._job = None
        if not self.boxes:
            self._draw()
            return
        target = self._index()
        self.pos = target if self.pos is None else self.pos + max(-0.3, min(0.3, target - self.pos))
        self._draw()
        if abs(self.pos - target) > 0.01:
            self._job = self.after(20, self._tick)

    def _draw(self):
        self.delete("all")
        self.boxes = self._layout()
        h = max(self.winfo_height(), 18)
        cy = h / 2
        if self.pos is None:
            self.pos = self._index()
        self.create_text(0, cy, text=self.text, anchor="w", font=self.font_fn(), fill=THEME["text"])
        for value, label, x0, x1 in self.boxes:
            self.create_line(x0 + 8, cy, x1 - 8, cy, width=h - 6, capstyle=tk.ROUND, fill="#1b3150")
        k0 = int(self.pos)
        k1 = min(k0 + 1, len(self.boxes) - 1)
        fr = self.pos - k0
        x0 = self.boxes[k0][2] + (self.boxes[k1][2] - self.boxes[k0][2]) * fr
        x1 = self.boxes[k0][3] + (self.boxes[k1][3] - self.boxes[k0][3]) * fr
        self.create_line(x0 + 8, cy, x1 - 8, cy, width=h - 4, capstyle=tk.ROUND, fill=_mix(self.bgc, THEME["accent"], 0.35))
        self.create_line(x0 + 8, cy, x1 - 8, cy, width=h - 8, capstyle=tk.ROUND, fill=THEME["accent"])
        chosen = self._index()
        for k, (value, label, a, b) in enumerate(self.boxes):
            self.create_text((a + b) / 2, cy, text=label, font=self.font_fn(bold=(k == chosen)),
                             fill="#06121f" if abs(self.pos - k) < 0.5 else THEME["text"])


class FrostSlider(tk.Canvas):
    """A slim slider with a glowing knob and its value."""

    def __init__(self, parent, text, variable, lo, hi, command, font_fn, bg):
        super().__init__(parent, height=font_fn()[1] + 14, bg=bg, width=40, highlightthickness=0, cursor="hand2")
        self.text, self.var, self.lo, self.hi = text, variable, lo, hi
        self.command, self.font_fn, self.bgc = command, font_fn, bg
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonPress-1>", self._drag)
        self.bind("<ButtonRelease-1>", lambda e: self.command and self.command())
        variable.trace_add("write", lambda *a: self._draw())

    def _geom(self):
        f = tkfont.Font(font=self.font_fn())
        x0 = f.measure(self.text) + 12
        x1 = max(x0 + 60, self.winfo_width() - 30)
        return x0, x1

    def _drag(self, e):
        x0, x1 = self._geom()
        frac = max(0.0, min(1.0, (e.x - x0) / (x1 - x0)))
        self.var.set(int(round(self.lo + frac * (self.hi - self.lo))))

    def _draw(self):
        self.delete("all")
        h = max(self.winfo_height(), 18)
        cy = h / 2
        x0, x1 = self._geom()
        frac = (self.var.get() - self.lo) / float(self.hi - self.lo)
        kx = x0 + (x1 - x0) * frac
        self.create_text(0, cy, text=self.text, anchor="w", font=self.font_fn(), fill=THEME["text"])
        self.create_line(x0, cy, x1, cy, width=6, capstyle=tk.ROUND, fill="#1b3150")
        self.create_line(x0, cy, kx, cy, width=6, capstyle=tk.ROUND, fill=THEME["accent"])
        self.create_oval(kx - 9, cy - 9, kx + 9, cy + 9, outline="", fill=_mix(self.bgc, THEME["accent"], 0.3))
        self.create_oval(kx - 6, cy - 6, kx + 6, cy + 6, outline="", fill="#f4fbff")
        self.create_text(x1 + 8, cy, text=str(self.var.get()), anchor="w", font=self.font_fn(small=True),
                         fill=THEME["muted"])


# ----------------------------------------------------------------------
# Main hint panel + scanning loop
# ----------------------------------------------------------------------

class OverlayHintApp:
    POLL_SECONDS = 0.25

    def __init__(self, root):
        self.root = root
        self.root.title("♞ Chess Hints")
        cfg = load_config()

        self.bbox = tuple(cfg["bbox"]) if cfg.get("bbox") else None
        self.human_plays_white = cfg.get("human_plays_white", True)
        self.always_on_top = tk.BooleanVar(value=cfg.get("always_on_top", True))
        self.hints_count = tk.IntVar(value=cfg.get("hints_count", 3))
        self.text_size = tk.StringVar(value=cfg.get("text_size", "Medium"))
        self.sensitivity = tk.IntVar(value=cfg.get("sensitivity", 18))
        self.speech_on = tk.BooleanVar(value=SPEECH_AVAILABLE)
        self.snow_on = tk.BooleanVar(value=cfg.get("snow", True))
        self.autoplay_on = tk.BooleanVar(value=cfg.get("autoplay", False))
        self._auto_move = None        # a move this app is playing on the website right now
        self._auto_busy = False
        self._shown_top = None

        self.root.configure(bg=THEME["bg"])
        self.root.attributes("-topmost", self.always_on_top.get())
        pos = cfg.get("panel_pos")
        self.root.geometry(f"+{pos[0]}+{pos[1]}" if pos else "+40+40")

        self.board = chess.Board()
        self.board_lock = threading.Lock()  # self.board is touched from two threads; always lock it
        self.board_overlay = BoardOverlay(root)
        self.last_stable = None
        self.scanning = False
        self.scan_gen = 0            # bumped whenever scanning (re)starts; older scan threads see it and stop
        self.position_version = 0    # bumped on every move/new game; hints for an older position get thrown away
        self.quick_baseline = None   # last quick screenshot (may include our arrows); only used to notice "something changed"
        self.history_frames = []     # one screenshot per position so far (None where unseen), for recognising takebacks
        self.occupancy = OccupancyModel()
        self.memory = PieceMemory(MEMORY_PATH)   # what this site's pieces look like
        self.synced = False          # do we know the position on screen yet?
        self.turn_guessed = False    # was whose-turn-it-is a guess? (corrected by the next move)
        self._unexplained_since = None
        self._next_read_try = 0.0
        self._told_unreadable = False
        self._failed_read_ref = None   # screenshot at the last failed full read (don't retry until it changes)
        self._failed_read_at = 0.0
        self._last_unexplained = None
        # Tk variables must only be touched from the main thread; the scan
        # thread reads these plain copies instead.
        self.sensitivity_value = self.sensitivity.get()
        self.sensitivity.trace_add("write", lambda *a: setattr(self, "sensitivity_value", self.sensitivity.get()))
        self.pending_best_move = None   # the #1 suggestion the human is currently being shown
        self._shown_moves = None
        self.streak = 0                  # consecutive times their actual move matched it

        self.status_var = tk.StringVar(value="Not calibrated yet — click Calibrate Board below.")

        self.streak_var = tk.StringVar(value="")
        self.eval_var = tk.StringVar(value="")

        self._build_ui()

        if not SCREEN_CAPTURE_AVAILABLE:
            messagebox.showerror("Missing package", "Please run:  pip install Pillow")
        if not SPEECH_AVAILABLE:
            self.speech_on.set(False)

        if self.bbox:
            self.status_var.set("Reading the position…")
            self.board_overlay.show(self.bbox)
            self.start_scanning()
            self.root.after(600, self._startup_check)
        elif SCREEN_CAPTURE_AVAILABLE:
            self.status_var.set("❄ Looking for your chessboard…")
            self.root.after(800, self.calibrate)

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        threading.Thread(target=ENGINE.warm_up, daemon=True).start()

    # ---------------- UI construction ----------------

    def _build_ui(self):
        root = self.root
        self.header = SnowHeader(root)
        self.header.canvas.pack(fill="x")
        self.header.set_enabled(self.snow_on.get())
        animated = lambda: self.snow_on.get()
        self.board_overlay.animate = animated
        outer = tk.Frame(root, bg=THEME["bg"], padx=8, pady=4)
        outer.pack(fill="both", expand=True)
        card = dict(bg=THEME["panel"], padx=8, pady=5, highlightbackground=THEME["border"], highlightthickness=1)
        wrap = PANEL_WIDTH - 46

        # --- Status card, with a glowing strip that shows the mood ---
        status_card = tk.Frame(outer, bg=THEME["panel"], highlightbackground=THEME["border"], highlightthickness=1)
        status_card.pack(fill="x", pady=(5, 4))
        self.mood_strip = tk.Frame(status_card, width=4, bg=THEME["border"])
        self.mood_strip.pack(side="left", fill="y")
        status_body = tk.Frame(status_card, bg=THEME["panel"], padx=7, pady=5)
        status_body.pack(side="left", fill="both", expand=True)
        self.status_label = tk.Label(status_body, textvariable=self.status_var,
                                      font=self._font(bold=True), wraplength=wrap,
                                      justify="left", bg=THEME["panel"], fg=THEME["text"])
        self.status_label.pack(anchor="w")
        self.streak_label = tk.Label(status_body, textvariable=self.streak_var, wraplength=wrap,
                                      font=self._font(bold=True), bg=THEME["panel"], fg=THEME["good"])
        # only takes up space when there's a streak to show
        self.streak_var.trace_add("write", lambda *a: self._fit_streak())
        self.mood = "wait"
        self._mood_job = None

        # --- Evaluation bar ---
        eval_card = tk.Frame(outer, **card)
        eval_card.pack(fill="x", pady=(0, 4))
        self.eval_bar = EvalBar(eval_card, animated)
        self.eval_bar.canvas.pack(fill="x", pady=(1, 2))
        tk.Label(eval_card, textvariable=self.eval_var, font=self._font(small=True),
                 bg=THEME["panel"], fg=THEME["muted"]).pack(anchor="w")

        # --- Moves: gem badges colored like the arrows on the board ---
        moves_card = tk.Frame(outer, bg=THEME["panel"], padx=4, pady=4,
                              highlightbackground=THEME["border"], highlightthickness=1)
        moves_card.pack(fill="x", pady=(0, 5))
        self.moves = MoveList(moves_card, self._font, animated)
        self.moves.canvas.pack(fill="x")
        self.buttons = []
        if MOUSE.available():
            self.play_btn = self._make_button(outer, "🤖 Play it for me", self.play_for_me)
            self.play_btn.pack(fill="x", pady=(0, 5))

        # --- Main buttons ---
        btns = tk.Frame(outer, bg=THEME["bg"])
        btns.pack(fill="x")
        self._make_button(btns, "📐 Find board", self.calibrate).grid(row=0, column=0, padx=(0, 3), sticky="ew")
        self.color_btn = self._make_button(btns, self.color_label(), self.toggle_color)
        self.color_btn.grid(row=0, column=1, padx=3, sticky="ew")
        self._make_button(btns, "♻ New", self.new_game).grid(row=0, column=2, padx=(3, 0), sticky="ew")
        for c in range(3):
            btns.grid_columnconfigure(c, weight=1, uniform="btn")

        # --- Settings toggle ---
        self.settings_shown = tk.BooleanVar(value=False)
        self.settings_toggle_btn = self._make_button(outer, "⚙ Settings  ▾", self.toggle_settings)
        self.settings_toggle_btn.pack(fill="x", pady=(4, 0))

        self.settings_frame = tk.Frame(outer, bg=THEME["panel2"], padx=8, pady=5)
        self._build_settings(self.settings_frame)
        # starts hidden; toggle_settings() packs it in when opened

    def set_mood(self, mood):
        """The glowing strip beside the status: pulses ice-blue on his turn,
        dims while waiting for the bot, gold after a win."""
        self.mood = mood
        if self._mood_job is None:
            self._mood_tick()

    def _mood_tick(self):
        self._mood_job = None
        colors = {"turn": THEME["accent"], "wait": THEME["border"], "win": TIER_COLORS["win"], "lost": "#8a96aa"}
        base = colors.get(self.mood, THEME["border"])
        if self.mood == "turn" and self.snow_on.get():
            v = 0.5 + 0.5 * math.sin(time.time() * 3.0)
            self.mood_strip.config(bg=_mix(THEME["border"], base, 0.45 + 0.55 * v))
            self._mood_job = self.root.after(80, self._mood_tick)
        else:
            self.mood_strip.config(bg=base)

    def _fit_streak(self):
        if self.streak_var.get():
            self.streak_label.pack(anchor="w", pady=(2, 0))
        else:
            self.streak_label.pack_forget()

    def _build_settings(self, parent):
        bg = THEME["panel2"]
        f = self._font
        self.settings_controls = [
            FrostToggle(parent, "❄ Animations & effects", self.snow_on, self.apply_snow, f, bg),
            FrostToggle(parent, "🔊 Read hints aloud", self.speech_on, self.save_settings, f, bg),
            FrostToggle(parent, "📌 Stay on top of other windows", self.always_on_top, self.apply_always_on_top, f, bg),
        ] + ([FrostToggle(parent, "🤖 Autoplay: play the best move every turn", self.autoplay_on, self.apply_autoplay, f, bg)]
             if MOUSE.available() else []) + [
            FrostChoice(parent, "Hints shown", self.hints_count, [(1, "1"), (2, "2"), (3, "3")],
                        self.save_settings, f, bg),
            FrostChoice(parent, "Text size", self.text_size,
                        [("Small", "Small"), ("Medium", "Medium"), ("Large", "Large")], self.apply_text_size, f, bg),
            FrostSlider(parent, "Sensitivity", self.sensitivity, 5, 40, self.save_settings, f, bg),
        ]
        for ctl in self.settings_controls:
            ctl.pack(fill="x", pady=1)
        engine_name = "Stockfish (strong)" if STOCKFISH_PATH else "built-in search"
        tk.Label(parent, text=f"Hint engine: {engine_name}", font=self._font(small=True), fg=THEME["muted"],
                 bg=bg).pack(anchor="w", pady=(4, 0))

    def _make_button(self, parent, text, command):
        btn = FrostButton(parent, text, command, self._font, height=self._font_px() + 14)
        self.buttons.append(btn)
        return btn

    def _font_px(self):
        return FONT_SIZES.get(self.text_size.get(), 9) + 4

    def _font(self, bold=False, small=False):
        size = FONT_SIZES.get(self.text_size.get(), 9) - (1 if small else 0)
        return ("Arial", size, "bold") if bold else ("Arial", size)

    def apply_text_size(self):
        for widget in (self.status_label, self.streak_label):
            widget.config(font=self._font(bold=True))
        self.moves.refresh_fonts()
        for b in self.buttons:
            b.config(height=self._font_px() + 14)
            b._draw()
        for ctl in getattr(self, "settings_controls", []):
            ctl.config(height=self._font()[1] + 14)
            ctl._draw()
        self.save_settings()

    def _set_moves_text(self, content):
        """content is either a plain string (status message) or a list of
        (rank_index, explanation) pairs, shown with gem badges colored like
        the arrows on the board."""
        self.moves.set(content)

    def apply_snow(self):
        self.header.set_enabled(self.snow_on.get())
        self.set_mood(self.mood)
        self.moves.refresh_fonts()
        self.save_settings()

    def apply_autoplay(self):
        self.save_settings()
        if self.autoplay_on.get():
            self.status_var.set("🤖 Autoplay is on — I'll play the best move each turn. Turn it off in Settings.")
            self._maybe_autoplay(self.position_version)

    def apply_always_on_top(self):
        self.root.attributes("-topmost", self.always_on_top.get())
        self.save_settings()

    def toggle_settings(self):
        shown = not self.settings_shown.get()
        self.settings_shown.set(shown)
        if shown:
            self.settings_frame.pack(fill="x", pady=(6, 0))
            self.settings_toggle_btn.config(text="⚙ Settings  ▴")
        else:
            self.settings_frame.pack_forget()
            self.settings_toggle_btn.config(text="⚙ Settings  ▾")

    def save_settings(self):
        save_config({
            "bbox": list(self.bbox) if self.bbox else None,
            "human_plays_white": self.human_plays_white,
            "sensitivity": self.sensitivity.get(),
            "always_on_top": self.always_on_top.get(),
            "hints_count": self.hints_count.get(),
            "text_size": self.text_size.get(),
            "panel_pos": [self.root.winfo_x(), self.root.winfo_y()],
            "snow": self.snow_on.get(),
            "autoplay": self.autoplay_on.get(),
        })

    # ---------------- evaluation bar ----------------

    def update_eval_bar(self, eval_pawns):
        if eval_pawns is None:
            self.eval_bar.set(None)
            self.eval_var.set("")
            return
        # White's share of the bar; +-5 pawns is already a big advantage,
        # so that's about where it caps.
        self.eval_bar.set(max(0.03, min(0.97, 0.5 + eval_pawns / 10.0)))
        if eval_pawns >= 900:
            self.eval_var.set("White has checkmate")
        elif eval_pawns <= -900:
            self.eval_var.set("Black has checkmate")
        elif abs(eval_pawns) < 0.3:
            self.eval_var.set("Even position")
        else:
            side = "White" if eval_pawns > 0 else "Black"
            self.eval_var.set(f"{side} ahead by about {abs(eval_pawns):.1f} pawns")

    def color_label(self):
        return "♔ White" if self.human_plays_white else "♚ Black"

    def toggle_color(self):
        self.human_plays_white = not self.human_plays_white
        self.color_btn.config(text=self.color_label())
        self.save_settings()
        self.new_game()

    def calibrate(self):
        self.scanning = False
        self.scan_gen += 1          # any running scan thread stops at its next check
        self.board_overlay.hide()   # never leave old arrows on screen while calibrating
        if SCREEN_CAPTURE_AVAILABLE:
            AutoCalibrator(self.root, self.board_overlay, self.on_calibrated)
        else:
            Calibrator(self.root, self.on_calibrated)

    def _startup_check(self):
        """Is the board still where it was last time? If a new game isn't
        visible there, look for the board elsewhere (the browser window may
        have moved or been resized) and switch to it automatically."""
        bbox = self.bbox

        def work():
            try:
                l, t, r, b = bbox
                pad = max(8, (r - l) // 8)
                around = grab_screen((l - pad, t - pad, r + pad, b + pad)).convert("L")
                if grid_fits(around, (pad, pad, pad + r - l, pad + b - t)):
                    return  # the board is still exactly there (at whatever move)
                self.root.after(0, lambda: self.root.attributes("-alpha", 0.0))
                time.sleep(0.2)
                found, white_bottom = auto_find_board()
            except Exception:
                import traceback
                log("startup check error:\n" + traceback.format_exc())
                return
            finally:
                self.root.after(0, lambda: self.root.attributes("-alpha", 1.0))

            def apply():
                if found:
                    log(f"board moved since last time; now at {found}")
                    self.on_calibrated(found, white_bottom)
                    self.status_var.set("❄ Found your board in its new spot — reading the position…")
                else:
                    self.status_var.set("I can't see the board where it was. Make sure it's on screen, "
                                        "then click 📐 Find board.")
            self.root.after(0, apply)
        threading.Thread(target=work, daemon=True).start()

    def _reset_tracking(self):
        """Forget everything about the previous screen. The next look at the
        board reads the position from scratch — whatever move the game is on.
        Called on calibration and on New Game."""
        with self.board_lock:
            self.board = chess.Board()
            self.position_version += 1
            self.last_stable = None
            self.quick_baseline = None
            self.history_frames = []
            self._last_unexplained = None
            self.synced = False
            self.turn_guessed = False
            self._unexplained_since = None
            self._next_read_try = 0.0
        self._failed_read_ref = None
        self.pending_best_move = None
        self.streak = 0
        self.streak_var.set("")

    def on_calibrated(self, bbox, white_bottom=None):
        self.bbox = bbox
        if white_bottom is not None and white_bottom != self.human_plays_white:
            self.human_plays_white = white_bottom
            self.color_btn.config(text=self.color_label())
        self.occupancy.reset()
        self._reset_tracking()
        self.save_settings()
        self.board_overlay.show(bbox)
        self.status_var.set("Found the board — reading the position…")
        self._set_moves_text("")
        self.start_scanning()

    def new_game(self):
        """Re-read the board from scratch (the app normally notices new games
        and takebacks by itself; this is a manual 'look again')."""
        self._reset_tracking()
        self.board_overlay.clear()
        self._set_moves_text("")
        self.eval_var.set("")
        self.eval_bar.set(None)
        self.status_var.set("Reading the board…")

    # ---------------- watching the board ----------------

    def start_scanning(self):
        if not self.bbox or not SCREEN_CAPTURE_AVAILABLE:
            return
        self.scan_gen += 1
        self.scanning = True
        threading.Thread(target=self._scan_loop, args=(self.scan_gen,), daemon=True).start()

    def _scan_loop(self, gen):
        while self.scanning and gen == self.scan_gen and self.bbox:
            try:
                self._poll_once()
            except Exception:
                import traceback
                log("scan error:\n" + traceback.format_exc())
            time.sleep(self.POLL_SECONDS)

    def _needed_squares(self, move, board=None):
        board = self.board if board is None else board
        needed = {move.from_square, move.to_square}
        if board.is_castling(move):
            rook_from = {chess.G1: chess.H1, chess.C1: chess.A1,
                         chess.G8: chess.H8, chess.C8: chess.A8}[move.to_square]
            needed.add(rook_from)
        if board.is_en_passant(move):
            needed.add(move.to_square + (-8 if board.turn == chess.WHITE else 8))
        return needed

    def _capture_clean(self):
        """A screenshot of the board guaranteed NOT to include our arrows.
        If Windows is already hiding the overlay from screenshots, or
        nothing is drawn, an ordinary screenshot already is one. Otherwise
        the overlay is moved off-screen for a split second, the screenshot
        taken, and the overlay put back."""
        overlay = self.board_overlay
        must_move = not (overlay.win32.get("hidden_from_capture") or not overlay.drawn_squares or not overlay.win)
        if must_move:
            moved = threading.Event()
            self.root.after(0, lambda: (overlay.set_out_of_the_way(True), moved.set()))
            if not moved.wait(2.0):
                return None
            time.sleep(0.08)  # let the screen redraw without it
        try:
            # Two quick looks: if the board isn't holding still (a piece is
            # mid-slide), don't decide anything yet — just look again soon.
            first = grab_frame(self.bbox)
            time.sleep(0.06)
            second = grab_frame(self.bbox)
        finally:
            if must_move:
                self.root.after(0, lambda: overlay.set_out_of_the_way(False))
        step = self._energy_step()
        if any(square_change(second, first, i, self.sensitivity_value, step)[1] for i in range(64)):
            return None
        return second

    def _screen_moved_since(self, quick, ref):
        step = self._energy_step()
        return any(square_change(quick, ref, i, self.sensitivity_value, step)[1] for i in range(64))

    def _poll_once(self):
        quick = grab_frame(self.bbox)
        if self._failed_read_ref is not None:
            # The last full read of this screen failed. Reading is costly (it
            # may search through openings), so only try again once the screen
            # has changed — or every 15 seconds, in case something was missed.
            if time.time() - self._failed_read_at < 15 and not self._screen_moved_since(quick, self._failed_read_ref):
                return
            self._failed_read_ref = None
        with self.board_lock:
            if (self.last_stable is not None and self.quick_baseline is not None and
                    not any(square_change(quick, self.quick_baseline, i, self.sensitivity_value,
                                          self._energy_step())[1] for i in range(64))):
                return  # nothing on screen has changed since last time
        # Something changed (a move, a takeback, the site's highlights, or our
        # own arrows). Decide what happened from a clean screenshot.
        clean = self._capture_clean()
        if clean is None:
            return
        if not self.synced:
            self._sync_from_screen(clean, quick, kind="synced")
            return
        with self.board_lock:
            hpw = self.human_plays_white

            diff_by_square, changed = {}, 0
            step = self._energy_step()
            for i in range(64):
                sq = screen_index_to_square(i, hpw)
                strength, is_changed = square_change(clean, self.last_stable, i, self.sensitivity_value, step)
                diff_by_square[sq] = strength
                if is_changed:
                    changed |= chess.BB_SQUARES[sq]
            if not changed:
                self.quick_baseline = quick  # only our own drawing changed; nothing happened in the game
                return

            observed = self.occupancy.mask(clean, hpw)

            def explain(board):
                if observed is not None:
                    return find_transition(board, changed, observed, diff_by_square)
                return self._fallback_transition(clean, changed, diff_by_square, board)

            result = explain(self.board)
            if result is None and self.turn_guessed and not self.board.move_stack:
                # We joined mid-game and had to guess whose turn it was. If the
                # change only makes sense with the other side to move, the
                # guess was wrong: fix it.
                flipped = self.board.copy()
                flipped.turn = not flipped.turn
                if flipped.is_valid():
                    result = explain(flipped)
                    if result is not None:
                        log("whose turn it was had been guessed wrong; corrected")
                        self.board = flipped
            if result is None:
                key = (changed, observed)
                if key != self._last_unexplained:
                    self._last_unexplained = key
                    self._unexplained_since = time.time()
                    log(f"waiting — can't explain change yet: changed={[chess.square_name(s) for s in chess.SquareSet(changed)]}"
                        f" occupancy={'known' if observed is not None else 'unknown'}")
                re_read = (self._unexplained_since is not None and time.time() - self._unexplained_since > 1.0
                           and time.time() >= self._next_read_try)
            else:
                re_read = False
        if result is None:
            if re_read:
                # Still can't explain what's on screen (e.g. taken back further
                # than we watched, or jumped around the game): read the whole
                # position again from scratch rather than waiting forever.
                self._next_read_try = time.time() + 2.0
                self._sync_from_screen(clean, quick, kind="resync")
            return
        with self.board_lock:
            self._last_unexplained = None
            self._unexplained_since = None
            was_human_turn = (self.board.turn == chess.WHITE) if hpw else (self.board.turn == chess.BLACK)

            kind, data = result
            if kind == "forward":
                for mv in data:
                    self.board.push(mv)
                self.history_frames += [None] * (len(data) - 1) + [clean]
            else:
                k = data if kind == "undo" else data[0]
                for _ in range(k):
                    self.board.pop()
                del self.history_frames[-k:]
                self.history_frames[-1] = clean
                if kind == "undo_then":
                    self.board.push(data[1])
                    self.history_frames.append(clean)
            self.position_version += 1
            self.last_stable = clean
            self.quick_baseline = None
            self.turn_guessed = False
            sure = observed is not None and observed == self.board.occupied
            if sure:
                self.occupancy.learn(clean, self.board, hpw)
            at_start = self.board.board_fen() == chess.STARTING_BOARD_FEN
            board_now = self.board.copy(stack=False)
            moves_text = " ".join(m.uci() for m in self.board.move_stack[-3:])
        # hints first, then learning (learning isn't urgent)
        self.root.after(0, lambda: self._on_position_changed(kind, data, was_human_turn, at_start))
        log(f"{kind}: {data if kind == 'undo' else data} -> last moves now: {moves_text}")
        if sure:
            self._learn_pieces(clean, board_now, hpw)
        clean.drop_image()

    def _sync_from_screen(self, clean, quick, kind):
        """Read the whole position from a screenshot and adopt it — used when
        the app starts watching (at any point in a game) and whenever it has
        lost track. Runs on the scan thread."""
        with self.board_lock:
            hint = self.human_plays_white
        res = read_position(clean, self.memory, white_bottom_hint=hint)
        if res is None:
            ok, wb = looks_like_start_position(clean)
            if ok:
                res = ReadResult(chess.Board(), hint if wb is None else wb, "start", "start")
        if res is None:
            self._failed_read_ref = quick
            self._failed_read_at = time.time()
            if kind == "synced" and not self._told_unreadable:
                self._told_unreadable = True
                log("can't read this position yet")
                self.root.after(0, lambda: self.status_var.set(
                    "I can see the board but can't recognise these pieces yet. Start a new game once "
                    "(any time) so I can learn them — after that I can join any game at any move."))
            self._next_read_try = time.time() + 2.0
            return
        with self.board_lock:
            if kind == "resync" and res.board.board_fen() == self.board.board_fen() \
                    and res.white_bottom == self.human_plays_white:
                # same pieces as we thought: nothing to fix, just accept the screen
                self.last_stable = clean
                self.quick_baseline = quick
                self._unexplained_since = None
                return
            flipped = res.white_bottom != self.human_plays_white
            self.human_plays_white = res.white_bottom
            self.board = res.board
            self.turn_guessed = res.turn_from == "guess"
            self.position_version += 1
            self.last_stable = clean
            self.quick_baseline = quick
            self.history_frames = [clean]
            self.synced = True
            self._last_unexplained = None
            self._unexplained_since = None
            self.occupancy.learn(clean, self.board, res.white_bottom)
            board_now = self.board.copy(stack=False)
            human_turn = self.board.turn == self.human_plays_white
        self._told_unreadable = False
        self.root.after(0, lambda: self._on_synced(kind, res, human_turn, flipped))
        log(f"{kind}: read {board_now.fen()} ({res.how}, turn from {res.turn_from}, "
            f"{'white' if res.white_bottom else 'black'} at the bottom)")
        self._learn_pieces(clean, board_now, res.white_bottom)
        clean.drop_image()

    def _learn_pieces(self, frame, board, hpw):
        """Remember what each piece looks like on this site (runs off the
        main thread; saved every so often)."""
        try:
            views = frame_views(frame)
            if views is None:
                return
            for i in range(64):
                p = board.piece_at(screen_index_to_square(i, hpw))
                if p and views[i].occ > OCC_FRACTION:
                    self.memory.learn(views[i], p.symbol())
            if self.memory.unsaved >= 12:
                self.memory.save()
        except Exception:
            import traceback
            log("learning error:\n" + traceback.format_exc())

    def _on_synced(self, kind, res, human_turn, flipped):
        if flipped:
            self.color_btn.config(text=self.color_label())
            self.save_settings()
        self.board_overlay.clear()
        self._set_moves_text("")
        self.pending_best_move = None
        start = res.board.board_fen() == chess.STARTING_BOARD_FEN
        if kind == "resync":
            what = "↻ I re-read the board."
        elif start:
            what = "❄ New game — good luck!"
        else:
            what = f"❄ Joined the game — you're playing {'White' if res.white_bottom else 'Black'}."
        if res.board.is_game_over():
            self.status_var.set(f"{what} Game over!")
            self.set_mood("lost")
        elif human_turn:
            self.status_var.set(f"{what} Your turn — here are your best moves:")
            self.set_mood("turn")
            self.refresh_hints()
        else:
            self.status_var.set(f"{what} Waiting for the bot…")
            self.set_mood("wait")

    def _energy_step(self):
        """How big a change in sharp detail counts as a square changing:
        a good fraction of the gap between an empty and an occupied square."""
        t = self.occupancy.threshold
        return max(3.0, 0.4 * t) if t else 6.0

    def _fallback_transition(self, clean, changed, diff_by_square, board=None):
        """Used when occupied and empty squares can't be told apart on this
        board. Recognises a single forward move from which squares changed,
        and a takeback by squares returning to how they looked before."""
        hpw = self.human_plays_white
        board = self.board if board is None else board
        undone = board.copy()
        best_undo = None
        for k in range(1, len(board.move_stack) + 1):
            undone.pop()
            if len(self.history_frames) < k + 1 or self.history_frames[-1 - k] is None:
                continue
            old = self.history_frames[-1 - k]
            d = content_diff_mask(board, undone)
            if d == 0 or (d & ~changed):
                continue
            reverted = True
            for sq in chess.SquareSet(d):
                i = square_to_screen_index(sq, hpw)
                to_old = cell_diff(clean.cells[i], old.cells[i])
                if to_old > max(self.sensitivity_value, 0.5 * cell_diff(clean.cells[i], self.last_stable.cells[i])):
                    reverted = False
                    break
            if reverted and (best_undo is None or chess.popcount(d) > best_undo[1]):
                best_undo = (k, chess.popcount(d))
        if best_undo:
            return "undo", best_undo[0]

        candidates = [mv for mv in board.legal_moves
                      if not (sum(chess.BB_SQUARES[s] for s in self._needed_squares(mv, board)) & ~changed)]
        # a pawn reaching the end could become any piece: assume a queen,
        # which is what nearly everyone (and every bot) picks
        candidates = [mv for mv in candidates if mv.promotion in (None, chess.QUEEN)]
        if len(candidates) == 1:
            return "forward", candidates
        if len(candidates) > 1:
            strength = {mv: min(diff_by_square[s] for s in self._needed_squares(mv, board)) for mv in candidates}
            ranked = sorted(candidates, key=strength.get, reverse=True)
            if strength[ranked[0]] > 1.5 * strength[ranked[1]]:
                return "forward", [ranked[0]]
        return None

    def _on_move_detected(self, move, was_human_turn):
        self._on_position_changed("forward", [move], was_human_turn, False)

    def _on_position_changed(self, kind, data, was_human_turn, at_start):
        self.board_overlay.clear()  # whatever happened, the old arrows are out of date
        self._set_moves_text("")
        best, self.pending_best_move = self.pending_best_move, None

        auto_move, self._auto_move = self._auto_move, None
        if kind == "forward" and was_human_turn and auto_move is not None and data[0] == auto_move:
            # we played this one for him: no celebration, and the streak stays as it was
            what = "🤖 Played it for you."
            if len(data) == 2:
                what += f" The bot replied {data[1].uci()}."
        elif kind == "forward":
            moves = data
            # Gamified streak: if the human just played the #1 suggestion,
            # celebrate; otherwise quietly reset (no judgment — they might
            # have a better plan!).
            if was_human_turn and best is not None:
                if moves[0] == best:
                    self.streak += 1
                    self.streak_var.set(f"❄ That was the best move! {self.streak} in a row!"
                                         if self.streak > 1 else "❄ That was the best move!")
                    n = self.streak
                    if n >= 10:
                        self.header.celebrate(f"ICE KING ×{n}", "king", big=True)
                    elif n >= 5:
                        self.header.celebrate(f"BLIZZARD ×{n}", "blizzard", big=True)
                    elif n >= 3:
                        self.header.celebrate(f"ON A ROLL ×{n}", "roll")
                    else:
                        self.header.celebrate("BEST MOVE!" if n == 1 else "2 IN A ROW!", "best")
                else:
                    self.streak = 0
                    self.streak_var.set("")
            if len(moves) == 2:
                what = f"You played {moves[0].uci()}, the bot replied {moves[1].uci()}." if was_human_turn \
                    else f"Moves played: {moves[0].uci()}, {moves[1].uci()}."
            else:
                what = f"Bot played {moves[0].uci()}." if not was_human_turn else f"Move detected ({moves[0].uci()})."
        elif at_start:
            self.streak = 0
            self.streak_var.set("")
            self.eval_var.set("")
            self.eval_bar.set(None)
            what = "♻ New game detected — good luck!"
        else:
            k = data if kind == "undo" else data[0]
            what = f"↩ Takeback — undid {k} move{'s' if k > 1 else ''}."
            if kind == "undo_then":
                what += f" Then {data[1].uci()} was played."

        with self.board_lock:
            game_over = self.board.is_game_over()
            mated = self.board.is_checkmate()
            loser_is_white = self.board.turn == chess.WHITE
            is_human_turn = (self.board.turn == chess.WHITE) if self.human_plays_white \
                else (self.board.turn == chess.BLACK)
        if game_over:
            if mated and loser_is_white != self.human_plays_white:
                self.status_var.set(f"{what} 🏆 CHECKMATE — YOU WON!")
                self.header.victory()
                self.set_mood("win")
            else:
                self.status_var.set(f"{what} Game over — good game!")
                self.set_mood("lost")
        elif is_human_turn:
            self.status_var.set(f"{what} Your turn — here are your best moves:")
            self.set_mood("turn")
            self.refresh_hints()
        else:
            self.status_var.set(f"{what} Waiting for the bot…")
            self.set_mood("wait")


    # ---------------- playing a move for him ----------------

    def _maybe_autoplay(self, version):
        if not self.autoplay_on.get() or not MOUSE.available():
            return
        with self.board_lock:
            if version != self.position_version:
                return
        # a short pause so he can see the arrows before the piece moves
        self.root.after(900, lambda: self.play_for_me(auto=True, version=version))

    def _square_point(self, square):
        """Middle of a square in desktop pixels."""
        x1, y1, x2, y2 = self.bbox
        cw, ch = (x2 - x1) / 8, (y2 - y1) / 8
        file, rank = chess.square_file(square), chess.square_rank(square)
        col, row = (file, 7 - rank) if self.human_plays_white else (7 - file, rank)
        return x1 + (col + 0.5) * cw, y1 + (row + 0.5) * ch

    def play_for_me(self, auto=False, version=None):
        if self._auto_busy or not MOUSE.available():
            return
        with self.board_lock:
            stale = version is not None and version != self.position_version
            is_human_turn = (self.board.turn == chess.WHITE) if self.human_plays_white \
                else (self.board.turn == chess.BLACK)
            game_over = self.board.is_game_over()
            ver = self.position_version
        if stale or (auto and not self.autoplay_on.get()):
            return
        if not self.synced or not self.bbox or game_over:
            if not auto:
                self.status_var.set("There's no move to play right now.")
            return
        if not is_human_turn:
            if not auto:
                self.status_var.set("It's the bot's turn — wait for its move, then press again.")
            return
        move = self.pending_best_move
        if move is None:
            if not auto:
                self.status_var.set("❄ Still thinking… press again in a second.")
            return
        a, b = self._square_point(move.from_square), self._square_point(move.to_square)
        # the hint panel itself mustn't be in the way of the squares
        px, py = self.root.winfo_rootx(), self.root.winfo_rooty()
        pw, ph = self.root.winfo_width(), self.root.winfo_height()
        if any(px <= x <= px + pw and py <= y <= py + ph for x, y in (a, b)):
            self.status_var.set("Move this hint window off the board first, so I can reach the pieces.")
            return
        expl = self._shown_top[0][1] if self._shown_top else move.uci()
        self._auto_busy = True
        self._auto_move = move
        self.status_var.set(f"🤖 Playing {expl}…")
        threading.Thread(target=self._play_move_thread, args=(move, a, b, ver), daemon=True).start()

    def _play_move_thread(self, move, a, b, ver):
        def moved():
            with self.board_lock:
                return self.position_version != ver
        def wait(t):
            end = time.time() + t
            while time.time() < end:
                if moved():
                    return True
                time.sleep(0.05)
            return moved()
        ok = False
        try:
            home = MOUSE.position()
            # Try two clicks first (harmless on boards that only drag: the
            # piece just drops back), then dragging the piece.
            for how in ("clicks", "drag"):
                if how == "drag":
                    MOUSE.drag(a, b)
                else:
                    MOUSE.click(a); time.sleep(0.15); MOUSE.click(b)
                if move.promotion:
                    # many sites then ask which piece: the queen usually sits right on that square
                    time.sleep(0.35)
                    if not moved():
                        MOUSE.click(b)
                if wait(1.6):
                    ok = True
                    break
            try:
                MOUSE._move(*home)
            except Exception:
                pass
        except Exception:
            import traceback
            log("play-for-me error:\n" + traceback.format_exc())
        finally:
            self.root.after(0, lambda: self._play_done(ok, move))

    def _play_done(self, ok, move):
        self._auto_busy = False
        if ok:
            return  # the move was seen on the board; the status already says so
        self._auto_move = None
        if self.autoplay_on.get():
            self.autoplay_on.set(False)
            self.save_settings()
        self.status_var.set(f"I couldn't move the piece on this website — please play {move.uci()} yourself. "
                            "(Autoplay is off for now.)")
        log(f"play-for-me: move {move.uci()} not seen on screen")

    # ---------------- hints ----------------

    def refresh_hints(self):
        n = self.hints_count.get()  # read Tk variables here, on the main thread
        self._think_id = getattr(self, "_think_id", 0) + 1
        self.header.set_thinking(True)
        threading.Thread(target=self._compute_hints, args=(n, self._think_id), daemon=True).start()

    def _done_thinking(self, think_id):
        if think_id == getattr(self, "_think_id", 0):
            self.header.set_thinking(False)

    # A quick first answer so arrows appear almost immediately, then a
    # deeper look that quietly updates them if it changes its mind.
    QUICK_THINK, DEEP_THINK = 0.12, 0.7

    def _compute_hints(self, n, think_id=0):
        try:
            self._compute_hints_inner(n)
        finally:
            self.root.after(0, lambda: self._done_thinking(think_id))

    def _compute_hints_inner(self, n):
        with self.board_lock:
            board_copy = self.board.copy()
            version = self.position_version
        for first, think in ((True, self.QUICK_THINK), (False, self.DEEP_THINK)):
            with self.board_lock:
                if version != self.position_version:
                    return  # a move happened meanwhile; don't spend time on an old position
            try:
                top, eval_pawns, used_stockfish = get_top_moves_ex(board_copy, n=n, think_time=think)
            except Exception:
                import traceback
                log("hint error:\n" + traceback.format_exc())
                return
            self.root.after(0, lambda t=top, e=eval_pawns, f=first: self._show_hints(t, e, version, first=f))
            if not used_stockfish:
                break  # the built-in fallback search gives the same answer every time
        self.root.after(0, lambda: self._maybe_autoplay(version))

    def _show_hints(self, top, eval_pawns, version, first=True):
        with self.board_lock:
            stale = version != self.position_version
            is_human_turn = (self.board.turn == chess.WHITE) if self.human_plays_white \
                else (self.board.turn == chess.BLACK)
        if stale or not is_human_turn:
            return  # a move happened while these were being worked out; they'd be wrong now
        self.update_eval_bar(eval_pawns)
        if not top:
            self._set_moves_text("No moves found — is the game over?")
            self.pending_best_move = None
            return
        moves = [mv for mv, _ in top]
        if not first and moves == self._shown_moves:
            return  # the deeper look agrees — nothing to redraw
        self._shown_moves = moves
        self._shown_top = top
        self._set_moves_text([(i, expl) for i, (mv, expl) in enumerate(top)])
        self.pending_best_move = top[0][0]
        self.board_overlay.show_moves(top, self.human_plays_white)
        if first and self.speech_on.get():
            say("Your best move: " + top[0][1])

    def on_close(self):
        self.header.stop()
        if self.memory.unsaved:
            self.memory.save()
        threading.Thread(target=ENGINE.shutdown, daemon=True).start()
        self.save_settings()
        self.scanning = False
        self.scan_gen += 1
        self.board_overlay.hide()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = OverlayHintApp(root)
    root.mainloop()
