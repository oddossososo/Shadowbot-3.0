"""Dependency-free parser for Shadowbot's Lichess Elo picker."""
ELO_MIN = 400
ELO_MAX = 3000

def parse_elo_command(message, ply=0):
    """Return (kind, value): number, max, expired, or (None, None)."""
    parts = (message or "").strip().lower().split()
    if not parts or parts[0] != "!elo":
        return None, None
    if len(parts) == 1 or len(parts) > 2:
        return "help", None
    if parts[1] in ("max", "full"):
        return "max", None
    try:
        value = int(parts[1])
    except (TypeError, ValueError):
        return None, None
    if ply >= 4:
        return "expired", None
    return "number", max(ELO_MIN, min(ELO_MAX, value))

def default_elo_for_opponent(opponent, speed):
    """Match a human's active time-control rating with a 50-point cushion."""
    speed = (speed or "blitz").lower()
    if speed not in ("bullet", "blitz", "rapid", "classical"):
        speed = "blitz"
    rating = opponent.get(speed + "Rating")
    if rating is None:
        rating = opponent.get("rating")
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        rating = 1500
    return max(ELO_MIN, min(ELO_MAX, rating + 50))
