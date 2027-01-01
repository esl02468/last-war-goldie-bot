"""Decide which Arms Race and VS chests are safe to claim.

This only reads text already on screen. It never chooses Buy, gems, or diamonds.
Collection stays off unless collect_event_chests is true.
"""
import re

BUY = re.compile(r"\b(buy|purchase|diamond|gems?)\b", re.I)
CLAIM = re.compile(r"^(claim|claim all|open|collect)$", re.I)
ARMS = re.compile(r"arms\s*race", re.I)
VS = re.compile(r"\b(vs|alliance duel)\b", re.I)


def _text(tok):
    return str(tok[2]).strip()


def event_tabs(tokens):
    """Return visible event names that match Arms Race or VS."""
    found = []
    for tok in tokens:
        text = _text(tok)
        if ARMS.search(text):
            found.append(("arms_race", tok))
        elif VS.search(text):
            found.append(("vs", tok))
    return found


def safe_claims(tokens, want_arms=True, want_vs=True):
    """Claim buttons on an Arms Race or VS screen, excluding anything beside Buy."""
    names = " ".join(_text(t) for t in tokens)
    on_arms = bool(ARMS.search(names))
    on_vs = bool(VS.search(names))
    if not ((want_arms and on_arms) or (want_vs and on_vs)):
        return []
    claims = []
    for tok in tokens:
        if not CLAIM.match(_text(tok)):
            continue
        near_buy = any(
            BUY.search(_text(other)) and abs(other[0] - tok[0]) < 160 and abs(other[1] - tok[1]) < 80
            for other in tokens
        )
        if near_buy:
            continue
        claims.append(tok)
    return claims


def should_collect(cfg, queues_busy):
    """Balance: only collect when the option is on and marches are already waiting."""
    if not cfg.get("collect_event_chests", False):
        return False
    if cfg.get("chest_collect_when_queues_busy", True) and not queues_busy:
        return False
    return True
