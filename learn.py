"""Review the last Goldie run and propose fixes. Does not change bot code, config, or the game.

Reads bot.log, attacks.csv, and saved screenshots. Writes learn/latest.json and learn/latest.md.
Never spends gems, never starts or stops farming, and never enables the world-map zombie fallback.
"""
import csv
import json
import os
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "bot.log")
ATTACKS = os.path.join(HERE, "attacks.csv")
SHOTS = os.path.join(HERE, "shots")
OUT = os.path.join(HERE, "learn")

PATTERNS = {
    "attack_button_missing": re.compile(r"'attack' button not found", re.I),
    "march_button_missing": re.compile(r"'march' button not found|march button not found", re.I),
    "invasion_search_unavailable": re.compile(r"Couldn't reach Events > Zombie Invasion > Search"),
    "world_map_regular_zombies": re.compile(r"World-map Search -> zombie popup"),
    "wrong_target": re.compile(r"not Goldies|skipped that spot", re.I),
    "empty_screenshot": re.compile(r"empty screenshot", re.I),
    "crash": re.compile(r"Traceback|game window closed", re.I),
    "self_heal_failed": re.compile(r"self-heal failed", re.I),
    "out_of_stamina": re.compile(r"out of stamina|No free stamina items left above the reserve", re.I),
    "scheduled_chest_check": re.compile(r"Chores: scheduled chest check"),
    "chest_schedule_error": re.compile(r"Chores: invalid chest schedule"),
    "chest_slot_changed": re.compile(r"Chores: chest check stopped because the Arms Race slot changed"),
    "goldie_attack": re.compile(r"Attack #\d+ sent"),
    "invasion_goldie": re.compile(r"Searched -> nearest Invading Zombie"),
}


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()


def last_run(lines):
    starts = [i for i, line in enumerate(lines) if "Window: Last War" in line]
    if not starts:
        return lines
    return lines[starts[-1]:]


def count_shots():
    n = 0
    if not os.path.isdir(SHOTS):
        return 0
    for root, _dirs, files in os.walk(SHOTS):
        n += sum(1 for name in files if name.lower().endswith((".png", ".jpg", ".jpeg")))
    return n


def attack_rows():
    if not os.path.exists(ATTACKS):
        return []
    with open(ATTACKS, encoding="utf-8", errors="replace", newline="") as f:
        return list(csv.DictReader(f))


def proposals(counts):
    out = []
    if counts["world_map_regular_zombies"]:
        out.append("Regular zombies were attacked through the world-map Search fallback. Keep that fallback off and farm Goldies only.")
    if counts["invasion_search_unavailable"] >= 3 and not counts["invasion_goldie"]:
        out.append("Events > Zombie Invasion > Search failed repeatedly. Wait and retry for Goldies; do not attack regular zombies.")
    if counts["attack_button_missing"] >= 2:
        out.append("The Attack button was missed more than once. Review the saved screenshots before changing tap targets.")
    if counts["march_button_missing"] >= 2:
        out.append("The March button was missed more than once. Check whether queues were busy before treating it as a miss.")
    if counts["wrong_target"] >= 2:
        out.append("Find tapped things that were not Goldies. Prefer Invasion search and skip those spots.")
    if counts["empty_screenshot"] or counts["crash"]:
        out.append("A capture or crash showed up in the log. Check empty screenshots before relaunching the game.")
    if counts["self_heal_failed"] >= 3:
        out.append("Self-heal failed repeatedly. Review unknown-screen screenshots.")
    if counts["out_of_stamina"]:
        out.append("The run ended with no free stamina above the reserve. This is not a code failure, and gems must stay unused.")
    if counts.get("chest_schedule_error"):
        out.append("Chest collection was skipped because its schedule settings were invalid. Review the chest schedule settings while the bot is stopped.")
    if counts.get("chest_slot_changed"):
        out.append("A chest check crossed an Arms Race slot boundary. Consider starting the end-of-slot checks earlier.")
    if not out:
        out.append("No repeated failure stood out in the last run. No code change proposed.")
    return out


def review():
    run = last_run(read_lines(LOG))
    counts = {name: sum(1 for line in run if pat.search(line)) for name, pat in PATTERNS.items()}
    rows = attack_rows()
    report = {
        "run_start": run[0] if run else "",
        "run_end": run[-1] if run else "",
        "counts": counts,
        "saved_screenshots": count_shots(),
        "attack_rows": len(rows),
        "proposals": proposals(counts),
        "applied": False,
        "note": "Proposals only. Code is not changed automatically, gems are not spent, and regular zombies are not a farming target.",
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    lines = [
        "# Goldie learning review",
        "",
        f"Run start: {report['run_start']}",
        f"Run end: {report['run_end']}",
        f"Saved screenshots: {report['saved_screenshots']}",
        "",
        "## Counts",
    ]
    for name, value in counts.items():
        lines.append(f"- {name}: {value}")
    lines += ["", "## Proposals"]
    lines += [f"- {p}" for p in report["proposals"]]
    lines += ["", report["note"], ""]
    with open(os.path.join(OUT, "latest.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return report


def main():
    report = review()
    print(json.dumps({"proposals": report["proposals"], "applied": False}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
