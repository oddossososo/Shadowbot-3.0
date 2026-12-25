"""Lichess rated-game strength policy."""

RATED_ELO_REPLY = "Rated games always run at full power per Lichess Fair Play rules! Challenge me to a Casual game to use !elo 100–3000."


def elo_settings_for_game(rated: bool, requested_elo: int = 3000) -> tuple[bool, int]:
    """Return (UCI_LimitStrength, UCI_Elo); rated games are always uncapped."""
    if rated:
        return False, 3000
    return (True, max(100, min(3000, int(requested_elo)))) if requested_elo != 3000 else (False, 3000)


def elo_request_policy(rated: bool, command: str, value: int | None = None):
    """Return action, strength-limit flag, rating and optional user reply."""
    if rated and command in ("number", "max"):
        return "reject", False, 3000, RATED_ELO_REPLY
    if command == "number" and value is not None:
        return "accept", True, max(100, min(3000, int(value))), None
    if command == "max":
        return "accept", False, 3000, None
    return "ignore", False, 3000, None


def rated_mode_allowed(value=None):
    """Rated play is opt-in only; the literal environment value 'true' enables it."""
    import os
    if value is None:
        value = os.environ.get("SHADOWBOT_ALLOW_RATED", "false")
    return str(value).strip().lower() == "true"


def challenge_is_allowed(challenge, allow_rated=False):
    """Accept standard real-time challenges, rejecting rated unless explicitly enabled."""
    if not isinstance(challenge, dict):
        return False
    if bool(challenge.get("rated", False)) and not allow_rated:
        return False
    variant_info = challenge.get("variant") or {}
    variant = variant_info.get("key") if isinstance(variant_info, dict) else variant_info
    time_control = challenge.get("timeControl") or {}
    if not isinstance(time_control, dict):
        return False
    try:
        limit = int(time_control.get("limit") or 0)
    except (TypeError, ValueError):
        return False
    return variant == "standard" and limit >= 60


def run_engine_with_recovery(board, search, reset, fallback, attempts=2, on_error=None):
    """Retry a failed engine search after reset, then return a guaranteed legal fallback."""
    for attempt in range(max(1, int(attempts))):
        try:
            move = search()
            if move is None or move not in board.legal_moves:
                raise RuntimeError("Engine returned no move or an illegal move")
            return move
        except Exception as exc:
            if on_error is not None:
                on_error(attempt + 1, exc)
            try:
                reset()
            except Exception as reset_exc:
                if on_error is not None:
                    on_error(attempt + 1, reset_exc)
    move = fallback()
    if move not in board.legal_moves:
        legal = list(board.legal_moves)
        return legal[0] if legal else None
    return move
