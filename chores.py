"""Pick safe mundane alliance and reward actions from on-screen text.

Every chore is off unless its option is on. Never chooses Buy, gems, diamonds,
or a donation that costs gems.
"""
import re

import chests

BUY = re.compile(r"\b(buy|purchase|diamonds?|gems?)\b", re.I)

OPTIONS = {
    "alliance_help": "alliance_help",
    "alliance_tech": "alliance_tech_donate",
    "daily_rewards": "claim_daily_rewards",
    "idle_rewards": "claim_idle_rewards",
    "mail_rewards": "claim_mail_rewards",
    "alliance_gifts": "claim_alliance_gifts",
}

HELP = re.compile(r"^(help all|help)$", re.I)
DONATE = re.compile(r"^donate$", re.I)
CLAIM = re.compile(r"^(claim|claim all|collect)$", re.I)
DAILY = re.compile(r"daily (reward|mission|login)", re.I)
IDLE = re.compile(r"idle reward", re.I)
MAIL = re.compile(r"\bmail\b", re.I)
GIFT = re.compile(r"alliance gift", re.I)
TECH = re.compile(r"alliance tech", re.I)


def _text(tok):
    return str(tok[2]).strip()


def _near_buy(tok, tokens):
    return any(
        BUY.search(_text(other)) and abs(other[0] - tok[0]) < 180 and abs(other[1] - tok[1]) < 90
        for other in tokens
    )


def enabled_chores(cfg):
    on = []
    if cfg.get("collect_event_chests", False):
        on.append("event_chests")
    for name, key in OPTIONS.items():
        if cfg.get(key, False):
            on.append(name)
    return on


def should_run_chores(cfg, queues_busy):
    if not enabled_chores(cfg):
        return False
    if cfg.get("chores_when_queues_busy", True) and not queues_busy:
        return False
    return True


def planned_actions(tokens, cfg):
    """Return [(kind, token)] for safe visible actions. Does not click."""
    if not enabled_chores(cfg):
        return []
    screen = " ".join(_text(t) for t in tokens)
    actions = []
    if cfg.get("collect_event_chests", False):
        for tok in chests.safe_claims(
            tokens,
            want_arms=cfg.get("collect_arms_race_chests", True),
            want_vs=cfg.get("collect_vs_chests", True),
        ):
            actions.append(("event_chest", tok))
    if cfg.get("alliance_help", False):
        for tok in tokens:
            if HELP.match(_text(tok)) and not _near_buy(tok, tokens):
                actions.append(("alliance_help", tok))
    if cfg.get("alliance_tech_donate", False) and TECH.search(screen):
        for tok in tokens:
            if DONATE.match(_text(tok)) and not _near_buy(tok, tokens):
                actions.append(("alliance_tech", tok))
    for key, kind, marker in (
        ("claim_daily_rewards", "daily_rewards", DAILY),
        ("claim_idle_rewards", "idle_rewards", IDLE),
        ("claim_mail_rewards", "mail_rewards", MAIL),
        ("claim_alliance_gifts", "alliance_gifts", GIFT),
    ):
        if not cfg.get(key, False) or not marker.search(screen):
            continue
        for tok in tokens:
            if CLAIM.match(_text(tok)) and not _near_buy(tok, tokens):
                actions.append((kind, tok))
    return actions
