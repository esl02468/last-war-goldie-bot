# Scheduled Arms Race and VS chest collection

Chest collection is optional and **off by default**. This version was tested offline with simulated screens; check it carefully before relying on it in the live game.

## Try it without opening the game

Unzip the package or clone the repository. From the folder containing `bot.py`:

```text
python event_schedule.py
python event_schedule.py --at 2027-01-01T20:19:00-05:00 --json
python -m unittest discover -s tests -v
```

On Windows, use `venv\Scripts\python.exe` after running `install.cmd`, or use `py -3`. The schedule viewer itself uses only the Python standard library. The full bot and its tests need the packages in `requirements.txt`.

## Enable collection

Stop the bot before changing or updating it. For an existing installation, keep your `config.json` and add the settings below. Never share your personal `config.json`; share `config.example.json`.

```json
{
  "collect_event_chests": true,
  "collect_arms_race_chests": true,
  "collect_vs_chests": true,
  "chest_collect_when_queues_busy": true,
  "chest_schedule_enabled": true,
  "chest_schedule_mode": "periodic",
  "chest_before_slot_end_minutes": 15,
  "chest_before_reset_minutes": 30,
  "chest_urgent_interval_seconds": 60,
  "allow_gem_spend": false
}
```

Merge these keys into the existing JSON object. You can also use the **Event chests** section of the control panel.

| Setting | Meaning |
| --- | --- |
| `collect_event_chests` | Master switch. Default `false`. |
| `chest_schedule_enabled` | Default `true` when collection is enabled. Set `false` to use the previous fixed-interval behavior. |
| `chest_schedule_mode` | `periodic` (default) checks at the start of a slot, every `chores_interval_seconds` (default 180), and more often near deadlines. `end_of_period` waits until a deadline window. |
| `chest_before_slot_end_minutes` | Start more frequent Arms Race checks this long before each slot ends. Default 15. |
| `chest_before_reset_minutes` | Start more frequent checks this long before daily reset. Default 30. |
| `chest_urgent_interval_seconds` | Time between checks during those deadline windows. Default 60. |

These timing windows are bot settings, not game rules. Invalid schedule settings disable scheduled chest collection and are written to the log.

## Time and behavior

- Server time is fixed at **UTC-2**. Daily reset and a new VS day start at **00:00 server time / 02:00 UTC**.
- In US Eastern time, reset is **9:00 PM EST** in winter and **10:00 PM EDT** in summer.
- Arms Race has six server-time slots: 00:00–04:00, 04:00–08:00, 08:00–12:00, 12:00–16:00, 16:00–20:00, and 20:00–24:00.
- The bot does not assume a phase theme. Check the theme and times shown in your game.
- A published guide says to wait five minutes after reset before earning VS points. If only VS collection is enabled, the routine post-reset check waits those five minutes. The bot does not perform or delay Goldie attacks for this.
- Goldie farming stays first. By default, chest checks happen only when all march queues are busy. If the queues never become busy before a deadline, the bot may miss that deadline rather than interrupt farming.
- When the Events icon is visible, scheduled collection opens Arms Race and VS, if selected, and claims visible safe Claim, Open, or Collect buttons. If Events cannot be opened, it only claims safe buttons already visible.
- If a slot changes between reading the screen and claiming, stale chest clicks are skipped.
- Chest collection never clicks Buy or spends gems or diamonds. It does not earn event points, swap Arms Race slots, or guarantee every chest.
- The bot relies on the computer's clock. Keep Windows time synchronized.
- `learn.py` remains a post-run review. It counts scheduled chest checks and only proposes changes; it does not apply them.

## Build a package

```text
python package_bot.py ../GoldieBot.zip
```

The packager requires Git and includes only tracked files, excluding local configuration, logs, and runtime screenshots.

## Sources

- [LWMA event calendar: server time and daily reset](https://lwma.tech/guides/event-calendar)
- [Last War Vault: Arms Race slots and claiming phase chests](https://lastwarvault.com/guides/general/arms-race-guide/)
- [Packsify: Arms Race and claiming phase chests early](https://www.packsify.com/blogs/last-war-arms-race-guide)
- [Last War Survival: VS reset and five-minute scoring delay](https://lastwarsurvival.com/guides/vs-days-schedule-guide)

These are community guides and the game can change. Automating the game may violate its Terms of Service and can get an account restricted or banned.
