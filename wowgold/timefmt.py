"""How long and how long ago, in words: one format everywhere. The addon's ns.Minutes, ns.Hours
and ns.Ago (Core.lua) and the web page's minutesText, hoursText and ago (web/app.js) say the
same for the same number (tests/test_timefmt.py runs all three on the same cases).

  minutes_text(45.4) -> "45 min"      minutes_text(119.6) -> "2h 0m" (never "1h 60m")
  hours_text(5.4)    -> "~5h"         hours_text(50)      -> "~2 days"
  ago_text(t - 200, t) -> "3 min ago" (whole minutes, hours and days gone by: never rounded up)
"""
import math


def minutes_text(m):
    """45 -> '45 min', 72.4 -> '1h 12m': rounded to the minute first, so 59.6 is '1h 0m'."""
    t = int(math.floor(max(0.0, float(m)) + 0.5))
    if t < 60:
        return f"{t} min"
    return f"{t // 60}h {t % 60}m"


def hours_text(h):
    """0 -> 'instant', 0.5 -> '<1h', 5.4 -> '~5h', 50 -> '~2 days'."""
    if h <= 0:
        return "instant"
    if h < 1:
        return "<1h"
    if h < 48:
        return f"~{int(math.floor(h + 0.5))}h"
    return f"~{int(math.floor(h / 24 + 0.5))} days"


def ago_text(ts, now):
    """'just now' (under a minute), '5 min ago', '3h ago' (under 2 days), '2 days ago'."""
    s = max(0, int(now - ts))
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 2 * 86400:
        return f"{s // 3600}h ago"
    return f"{s // 86400} days ago"
