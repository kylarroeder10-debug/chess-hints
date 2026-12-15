CHESS HINTS
============

There's really just ONE thing to use here:

    ▶ Play Chess Hints.vbs

Double-click that, and everything happens automatically — including a
real, strong chess engine (Stockfish) that's already included, so there's
nothing extra to download or set up. Nothing flashes or pops up on
screen when you launch it — it opens straight into the app window with
no black console window at all.

(The "_app" folder next to it holds the program's files and the chess
engine — you don't need to open it or touch anything inside. Just leave
it sitting there alongside "Play Chess Hints.vbs".)

FIRST TIME
-----------
1. Unzip this whole folder somewhere easy to find (Desktop is fine) —
   keep "Play Chess Hints.vbs" and the "_app" folder together.
2. Open your chess website with a game on screen — at ANY point in the
   game: a brand-new game, after the bot's first move (when he plays
   Black), or in the middle of a game.
3. Double-click "Play Chess Hints.vbs". The very first run shows a
   small friendly window saying it's setting itself up — that only
   takes about a minute and only happens once, ever.
4. It finds the chessboard on your screen by itself — no clicking.
   A blue outline appears around the board with the question "Found
   your chessboard!" — click "Yes, that's it!". It then reads every
   piece on the board, works out whether he's playing White or Black
   and whose turn it is, and shows his hints straight away if it's his
   move.
   If it can't find the board (or you click "No"), it asks you to
   click one empty square in the middle of the board instead, and if
   even that doesn't work, to click the board's two corners — which
   always works.
5. Done! Just play chess normally on the website from here — the panel
   updates itself automatically every time a move happens, showing the
   top moves and arrows pointing to them, numbered in order of which
   to try first.

WHAT'S IN THE PANEL NOW
--------------------------
- A living winter night sky across the top: northern lights rippling
  in green, violet and blue, twinkling stars, a glowing moon, snow
  falling in three layers of depth with wind gusts, and a frosty
  shimmer sweeping across the title. A little snowflake spins by the
  moon while the chess engine is thinking.
- Celebrations that grow with his streak of best moves: "BEST MOVE!",
  "ON A ROLL ×3", "BLIZZARD ×5", "ICE KING ×10" — each with a
  shockwave ring, a burst of spinning ice crystals and a flash. Winning
  a game sets off a full victory blizzard.
- Numbered arrows on the board for the top moves — gold "1" for the
  best, then green "2" and blue "3" — and matching glowing gem badges
  in the panel's move list, which slide in one after another. The best
  move's gem pulses gently.
- An evaluation bar, like real chess sites use, that glides smoothly
  to each new value with a glowing ice divider.
- A glowing strip beside the status that pulses on his turn.
- Rounded frosty buttons that glow on hover and ripple when clicked.
- The snow and effects stay in the panel only, never over the
  chessboard.
- The panel is kept small (about the size of a phone screen) so it
  doesn't crowd your screen. Drag it anywhere — it remembers the spot.
- "🤖 Play it for me": on his turn, press it and the app moves the
  best piece on the website for him (it briefly takes over the mouse,
  then puts it back). Handy when he's tired or cranky. It doesn't count
  toward his best-move streak. If the hint window is sitting on top of
  the board, drag it aside first so the app can reach the pieces.
- "📐 Find board" looks for the board again if you ever need to.
- An "⚙ Settings" section (click to expand/collapse) with sliding
  switches and selectors:
    • Animations & effects (on/off — off makes it completely still)
    • Read hints aloud (on/off)
    • Stay on top of other windows
    • Autoplay: plays the best move by itself every turn, about a
      second after the arrows appear (off unless you turn it on)
    • Hints shown (1, 2 or 3)
    • Text size (Small / Medium / Large)
    • Sensitivity (how easily it notices a square changed)
  These are all remembered between sessions.

EVERY TIME AFTER THAT
-----------------------
Just double-click "Play Chess Hints.vbs" whenever a game is on screen
— new or already going — and play. If the browser window moved or
changed size since last time, the app finds the board again by itself.

HOW FAST ARE THE HINTS?
--------------------------
Arrows usually appear within about half a second of the bot's move. The
first answer comes from a quick look; a moment later a deeper look
double-checks it and, if it finds something better, the arrows quietly
update. The chess engine starts once when the app opens and stays ready,
so the very first hint can take a second while it warms up.

JOINING A GAME AT ANY MOVE
------------------------------
The app recognises every piece on the board by sight, so it can start
at any point in a game. It came already knowing what this site's
pieces look like, and it keeps learning from every game it watches
(saved in _app\piece_memory.json).
- Whose turn it is: read from the site's last-move highlight. If it
  can't tell, it assumes it's his turn and corrects itself as soon as
  the next move shows otherwise.
- If the site ever shows a different piece style it doesn't know yet,
  it can still join in the first few moves of a game; in the middle of
  a game it will say it can't recognise the pieces rather than guess.
  Play one game from the start in that style and it learns them for
  good.

TAKEBACKS, NEW GAMES, FAST BOTS
----------------------------------
The app follows along with all of these on its own:
- Undoing / taking back moves on the site (any number of moves). If
  you take back further than it watched, it simply re-reads the board.
- Starting a new game on the site — no need to click anything.
- The bot replying instantly, so two moves happen at once.

ABOUT FINDING THE BOARD AUTOMATICALLY
-----------------------------------------
It looks for the shape of a chessboard: rows of evenly sized light and
dark squares, checked across the whole 8x8 grid and snapped onto the
exact square edges. It works at any point in a game. It always shows
you the outline to confirm before using it, and there are always the
simpler click-based ways if it can't find the board.

A FEW THINGS TO KNOW
----------------------
- It works out by itself whether he's playing White or Black. The
  "♔ White" button is only a backup if it ever gets that wrong.
- The "♻ New" button makes it re-read the board from scratch. It's
  only a backup — the app notices new games and takebacks by itself.
- The "Sensitivity" slider controls how easily it notices a square
  changed — slide it left if it's missing moves, right if it's
  triggering on nothing.
- It assumes pawns always promote to a Queen.

IF WINDOWS SHOWS A SECURITY WARNING
--------------------------------------
The very first time you run "Play Chess Hints.vbs", Windows may show a
blue "Windows protected your PC" box. This is normal — Windows shows
this for script files downloaded from the internet, just to make sure
you meant to run it. To continue: click "More info", then click
"Run anyway". This should only ever ask once.

ABOUT STOCKFISH
-----------------
The chess engine making the suggestions (stockfish.exe, inside _app)
is the real, official, free Stockfish engine, downloaded from its
official project on GitHub — not something I wrote. It's included so
you don't have to download or configure anything yourself.

IF SOMETHING STILL ISN'T RIGHT
---------------------------------
The app keeps a small diagnostics file at _app\chess_hints_log.txt —
it notes every move it detects and anything it got confused by. If
hints stop showing or a move gets missed, send that file along with a
description of what you saw; it shows exactly what the app decided.

A NOTE FROM ME
----------------
This was built and tested on a non-Windows machine, so if anything
looks or behaves oddly once you try it for real, tell me exactly what
you see and I'll dig in — that's completely normal for this kind of
screen-reading tool and easy to tune once I know what happened.
