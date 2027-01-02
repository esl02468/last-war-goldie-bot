# Last War Goldie Bot

A local, free helper for the **Last War: Survival** PC client on Windows. It finds **Goldies** (the gold Invading Zombies), attacks them with your free march queues, and refills stamina from **free items only**. It **never spends gems, diamonds or money**, and never presses Buy.

It works from screenshots and real mouse clicks. Nothing is injected into the game, and no data leaves your PC.

> **Status (Dec 2026, v3.3): live-tested on a 1326 x 831 game window.** The **Farm Goldie** desktop button (and the control panel's **Farm until empty** toggle) places that window automatically, raises it above other apps, and starts farming. Unattended runs found and attacked Goldies, refilled stamina from free items, and recovered from wrong screens. See *Live test results* below. If your window is a different size, use the guided **Capture buttons** step once, then set `client_size` in `config.json`.

## Disclaimer / use at your own risk

This is an **unofficial** project, not affiliated with or endorsed by the publisher of Last War: Survival. Automating the game **may violate the game's Terms of Service** and can get your account warned, restricted or banned. The software is provided **as is, with no warranty** (see LICENSE, MIT). You use it entirely at your own risk and are responsible for whatever happens to your account.

The bot is written so it **never spends gems, diamonds or money** and never presses a purchase button. That does not make it safe or allowed under the game's rules.

## Download and run (Windows)

You do not need to use git. After install, one desktop button runs it:

1. Install **Python 3.12 or newer** from [python.org](https://www.python.org/downloads/). On the installer, tick **Add python.exe to PATH**.
2. Download **[GoldieBot.zip](https://github.com/esl02468/last-war-goldie-bot/releases/latest/download/GoldieBot.zip)** from [Releases](https://github.com/esl02468/last-war-goldie-bot/releases). That link always points at the latest release (the versioned file GoldieBot-v3.3.zip is also attached). Unzip the folder (for example to C:\GoldieBot).
3. Double-click **install.cmd**. The first time this takes a few minutes. Wait until it says Done. It puts a **Farm Goldie** shortcut on your desktop.
4. Start **Last War**, log in, and leave it on the **world map**.
5. Double-click **Farm Goldie** on your desktop (or click **Farm until empty** in the control panel). One click places the game window at the size and position the bot expects (top-left, 1326 x 831), brings it in front of other apps, closes leftover popups, and farms until your free stamina is used up. Click the same shortcut (or **Stop farming**) to stop.

The control panel shows a live status line (farming, paused, attacks, stamina). **Press F12 to stop instantly** (works while the game has focus). If you move the mouse, the bot pauses and carries on about 20 seconds after you leave it alone. After a stop it will not take the mouse back or auto-restart.

More detail is in QUICKSTART.txt (plain English, five steps) in the same folder. If *Look now* circles nothing, click **1 Capture buttons (guided)** and follow the prompts.

Prefer git? git clone https://github.com/esl02468/last-war-goldie-bot.git then double-click install.cmd.

## What it does

- **Finds Goldies by itself.** It looks at the map picture for the Goldies' many small bright-gold coins and crowns. Gold mines, golden player bases, lumber crates, level badges and the HUD don't count; tests in `tests/` check this.
- **Strategy `auto` (default):** first a Goldie it can see on screen (no camera moves, fastest), then the in-game *Events > Zombie Invasion > Search*, which jumps to the nearest Goldie. Other choices: `find`, `nearest`, `search`, `ring` (old zoom-out scan).
- **Attack, then March.** The game picks the squad. It sends attacks back-to-back until all march queues are busy, then waits for one to come free (it reads *March Queues 3/4*).
- **Doesn't attack the same Goldie twice.** After a march the camera centres on the target; that spot (and earlier ones, moved along with the camera) is skipped for a while.
- **Stamina:** when stamina is low it opens *Regain Stamina* and uses the free 75 claim first, then your own 50- and 10-stamina items (keeping `reserve_50` of the 50s for you). **It never uses gems or diamonds and never presses Buy.** That option is locked off in code and in the control panel. When nothing free is left, it either waits for stamina to grow back or, with `--until-empty` / *Stop when stamina AND free items are used up*, stops cleanly.
- **Recovers by itself.** A screen check (map, Events page, popups, dialogs, March screen, reconnect, quit prompt) brings it back to the map: back arrow or close X first, then Reconnect, Escape (cancelling the quit prompt), then the self-healer. It never taps buttons with words like Buy, Use, Teleport or Quit. A watchdog restarts a frozen game, and `runner.py` restarts the bot after a crash with growing pauses.
- **Places the game window for you.** Before it starts, and again whenever the screen looks wrong or another window covers the game, it restores Last War to `client_pos` / `client_size` (default top-left, 1326 x 831) and raises it above other apps. Leftover player-profile or tile popups are dismissed with a safe empty-map tap (never Set Off, Confirm, Buy, or gems).
- **Pauses when you use the mouse.** If you move the mouse, the bot pauses and carries on 20 s after you leave it alone. **Press F12 to stop instantly.** The top-left screen corner, **Stop farming**, or a `STOP` file also ends it. A stop does not auto-restart.
- **Logs everything:** `bot.log` (text), `attacks.csv` (one line per attack, search, refill and recovery, with stamina before and after) and `stats.json` (live numbers shown in the control panel).

## Requirements

| | |
|---|---|
| OS | **Windows 10/11** (uses the Win32 API for the window, mouse and screenshots) |
| Python | **3.12 or newer** from [python.org](https://www.python.org/downloads/), with *"Add python.exe to PATH"* and *tcl/tk* ticked. Developed on 3.14. |
| Game | The **Last War: Survival Game PC client**, window title contains `Last War` |
| Display | The game window is moved to `client_pos` and resized to `client_size` if it is elsewhere, so leave room at the top-left of the screen. Find Goldies works at other sizes (it checks several zoom levels); the Goldie pictures were captured at 1326 × 831 and the older button pictures at 1584 × 1294, so recapture the buttons for your window |
| Optional | [Ollama](https://ollama.com) with `qwen2.5vl:7b` (`ollama pull qwen2.5vl:7b`) and about 9 GB of free RAM for the vision-model self-heal |

Python packages (pinned in `requirements.txt`): numpy, opencv-python, pillow, requests, rapidocr-onnxruntime, onnxruntime. The OCR is used to read stamina and dialog text, and the first run may download model files.

## Install

Same as **Download and run** above. install.cmd creates a env, installs the pinned packages and copies config.example.json to config.json (your settings stay local and are not uploaded).

## Find Goldies: how it decides

1. It takes a picture of the game window.
2. **Colour finder** (`finder.color_hits`): bright-gold pixels, joined into spots. A spot counts only if it has many separate gold bits, not much gold in its box, no single big gold piece, and not too much orange overall. That rules out mines and golden bases. Then it taps the white level badge in the middle.
3. **Picture finder:** `templates/gold_zombie*.png` and `goldie_far*.png` at several sizes. Tiny pictures (the level badge) need a 0.9 score and gold nearby, and never count alone. That was the old level-badge false positive.
4. Spots closer than 12% of the screen width form one group. Ranking: the biggest group first, then the one nearest the middle (`find_rank`). Places it already attacked are skipped.
5. If nothing is visible, it uses the in-game Search. Search in the current game opens the Goldie's Attack popup straight away. If Search shows *"next wave in ..."*, it waits.

**Try it without clicking anything:** `python finder.py some_screenshot.png` marks the Goldies on a copy (green = would tap). `selftest.cmd` runs the checks in `tests/`. In the control panel, **Look now (no clicks)** does this on the live window.

## Which strategy is best (measured live)

Every attack costs 10 stamina and hits one Goldie whatever the strategy, so stamina per Goldie is the same. What differs is **time per attack** and **march distance**. The real limit is your march queues: a squad has to walk there and back before the queue is free again.

| Strategy | Time to find + send | Typical march | Notes |
|---|---|---|---|
| On screen (`find`) | ~4 s | 20-85 s | Fastest when a Goldie is in view; no camera moves |
| Nearest on screen (`nearest`) | ~4 s | similar | Same finder, picks the closest to the middle |
| In-game Search (`search`) | ~6-10 s | 13-110 s | Always finds one while a wave is up; picks the nearest to the camera |
| Zoom-out ring (`ring`) | slow (many camera moves) | - | Kept only as a last fallback; not recommended |

So `auto` = on-screen first, Search when none is visible. Full numbers: *Live test results*.

## Live test results (Dec 2, 2026, one PC, game window 1326 x 831)

- **Short runs, 3 attacks each:** `find` = 3/3 sent (one double-target found and fixed); `search` = 3/3, starting on a wrong screen (stamina dialog open); `nearest` = 3/3, starting on the Events page (it backed out by itself) with a free stamina refill (8 -> 83, free 75 claim).
- **Unattended run (`runner.py --until-empty`, from 22:56 ET):** in the first 48 minutes it sent **54 attacks**, with **6 refills, all from free items** (50- and 10-stamina items; 0 gems, diamonds unchanged at 556). It had 3 failed steps (twice *March* missing because all queues had just filled, once a tap on something that wasn't a Goldie) and recovered from all 3 by itself in a few seconds.
- **Speed:** about **1 to 1.25 attacks per minute** with 3 free march queues (the 4th was gathering). About 70% of the time is spent waiting for a squad to come back, so march distance decides the speed: on-screen Goldies averaged **~55 s** of marching, Search targets **~95 s**. Finding a target took **~4 s** on screen and **~9 s** with Search.
- **Why `auto` is the default:** on-screen first (fastest, and the shortest marches while Goldies are near), Search as soon as none are in view (it found one every time while a wave was up: 39/39). Ring scan was not needed.

## Recapturing templates

The button pictures in `templates/` were captured at a 1326 x 831 game window. If yours is a different size and *Look now* or a run says a button isn't found, open the control panel and press **1 Capture buttons (guided)**. It asks for one item at a time in plain words, takes a picture, and you drag a box around the item. Old pictures go to `templates/old/`. The manual tool is `capture.py` / `capture.cmd`.

| Template | What to crop |
|---|---|
| `gold_zombie`, `goldie_far` | A Goldie close up / zoomed out (optional: the colour finder works without them) |
| `events_icon` | The Events button on the map |
| `tab_zombie_invasion` | The "Zombie Invasion" tab in Events |
| `inv_search` | The **Search** button on that tab |
| `back_arrow`, `close_x` | The back arrow at the bottom of Events, and the X of dialogs such as *Regain Stamina* |
| `attack` | **Attack** in the Goldie popup |
| `march` | **March** on the squad screen |
| `stamina_icon` | The lightning bolt next to your stamina number (top left) |
| `home`, `map_base`, `map_search` | Map buttons the screen check uses to know it's on the map |
| `squad_idle`, `unlikely`, `other_device` | Idle squad icon, "Unlikely to Win", "active on another device" |

## Configuration

`config.json` (made from `config.example.json`, ignored by git) holds only what you change; everything else comes from `config.example.json`. The control panel edits it for you.

| Key | Meaning |
|---|---|
| `mode` | `auto` (default), `find`, `nearest`, `search`, `ring` (also `--strategy`) |
| `strategy_order` | What `auto` tries, in order (default `find`, `search`, `ring`) |
| `stamina_refill` | Use free claims and your own stamina items (default on) |
| `allow_gem_spend` | **Locked off**: ignored even if set to true |
| `reserve_50` | Never use your last N 50-stamina items (default 50) |
| `refill_below`, `fill_to` | Refill when stamina drops under this, up to about this much |
| `stop_when_out_of_stamina` | `true` = stop when stamina and free items are used up (also `--until-empty`); `false` = wait every `stamina_poll_minutes` |
| `queue_wait`, `nothing_wait` | Seconds to wait when all march queues are busy / no Goldie was found |
| `skip_seconds`, `skip_radius` | How long and how wide to skip a spot already attacked |
| `pause_when_you_move_mouse` | Seconds of stillness before the bot carries on after you used the mouse (0 = off). **F12** always stops instantly. |
| `hung_restart_seconds`, `game_shortcut`, `max_game_restarts` | Watchdog: restart a frozen game (from the shortcut) |
| `color_*`, `find_*` | Goldie finder tuning (see *Finding* in the control panel) |
| `max_attacks`, `stop_at` | Hard cap (also `--max N`) and a clock time `"HH:MM"` to stop |
| `threshold`, `scales`, `ignore_rects`, `client_pos`, `client_size`, `window_title` | Picture matching, HUD areas to ignore, where the game window is placed (default 80,80 and 1326 x 831), the window's title |
| `heal_vlm`, `find_vlm_confirm`, `ollama_url`, `vlm_model` | Optional local vision model (off by default) |

## Run

> The bot moves your **real mouse**. If you touch the mouse it pauses; to stop, press **F12** (works while the game has focus).

```bat
Farm Goldie                     :: desktop shortcut (or farm.cmd): one click starts or stops farming
gui.cmd                         :: control panel: Farm until empty, Capture buttons, Look now, live numbers
look_now.cmd                    :: mark the Goldies on the live window, no clicks
selftest.cmd                    :: detection checks on the saved screenshots
run_dry.cmd                     :: one look + debug.png, no clicks
run_gold_zombies.cmd --max 1    :: one real attack, to check everything
run_gold_zombies.cmd            :: keep going (waits for stamina when free items are used up)
run_until_empty.cmd             :: keep going until stamina AND free items are used up, then stop
```

`run_*` start `runner.py`, which restarts the bot after a crash or a frozen game. Flags: `--strategy auto|find|nearest|search|ring`, `--max N`, `--until-empty`, `--dry`, `--no-home`, `--vlm`.

## Stop it

**Press F12 to stop instantly.** It works even while the game has focus. The bot runs hidden (no black console); logs go to `bot.log`. The bot will not take the mouse back or auto-restart after a stop.

Any one of these also works:
- Click **Stop** or **Stop farming** in the control panel (this kills the bot process tree right away).
- Move the mouse into the **exact top-left corner** of the screen (park it there about 3 seconds).
- Press **Ctrl+C** in the bot's console window.
- Click **Farm Goldie** again (it toggles; a second click just after a stop will not immediately restart).
- Create an empty file named **`STOP`** in the bot folder.

## Safety notes

- **Never spends gems, diamonds or money.** The refill code only clicks *Claim* or *Use* on the 75 / 50 / 10 stamina rows. It skips any row with *Buy*, refuses to click within reach of a *Buy* word, and `allow_gem_spend` is forced off. The self-healer never clicks words like Buy, Purchase, Diamond, Use, Confirm, Teleport or Quit.
- It uses stamina items you own, down to `reserve_50`. Set `stamina_refill` off to use none.
- Only one session per account: playing on another device logs the bot out. It sees the banner and stops.
- `bot.log`, `attacks.csv` and `shots/` may show your account. They are git-ignored; don't share them.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Game window containing 'Last War' not found` | Start the game, or set `window_title` in `config.json` to part of its real title |
| `No templates/gold_zombie*.png yet` / `Missing templates/march*.png` | Run `capture.cmd` and save those names |
| `Couldn't reach Events > Zombie Invasion > Search` | `events_icon`, `tab_zombie_invasion` or `inv_search` don't match your screen: recapture them |
| `'attack' button not found` | Recapture `attack` (and check whether your build skips that screen) |
| `is outside the game's client area` / `covered by another window` | Click **Farm Goldie** — it places and raises the game. The bot also re-places the window on its own if something covers it. |
| Clicks land in the wrong place | Resolution/DPI differs. Set Windows display scaling to 100% on the game's monitor, recapture templates |
| Install fails on an old Python | Install Python 3.12+ and delete the `venv` folder, then run `install.cmd` again |
| Self-heal does nothing | Ollama is optional. Install it and the model, set `heal_vlm` to `true` |

## Files

| File | Purpose |
|---|---|
| `bot.py` | Main loop: screen check, strategies, stamina, attack/march, stats |
| `place.py` | Places and raises the game window, dismisses leftover popups safely |
| `farm.py`, `farm.cmd` | One-button start/stop (`Farm Goldie` shortcut and the Farm until empty toggle) |
| `assets/farm.ico` | Icon for the desktop shortcut |
| `runner.py` | Supervisor: restarts the bot or a frozen game, stops on STOP / corner / out of stamina |
| `finder.py` | Goldie detection (colour + pictures), grouping, ranking; also a command-line tool |
| `heal.py` | Stuck-screen recovery (safe buttons only, learned fixes, optional vision model) |
| `winio.py` | Window, screenshots, mouse with safety guards (game window only, never covered spots) |
| `gui.py` | Control panel (`gui.cmd`) with the Farm until empty toggle and live status |
| `setup_wizard.py`, `capture.py` | Guided / manual button capture |
| `tests/` | Saved screenshots and `test_finder.py` (`selftest.cmd`) |
| `config.example.json` | All default settings |
| `templates/` | Button pictures (1326 x 831) |

## License

MIT, see `LICENSE`. Provided without warranty; see the disclaimer above.

## Scheduled Arms Race and VS chests

Optional chest collection can follow server time, daily reset, and Arms Race slots. It remains off by default. See [SCHEDULE.md](SCHEDULE.md) for settings and offline tests.
