"""Lichess rated-game strength policy."""

RATED_ELO_REPLY = "Rated games always run at full power per Lichess Fair Play rules! Challenge me to a Casual game to use !elo 100–3000."


def elo_settings_for_game(rated: bool, requested_elo: int = 3000) -> tuple[bool, int]:
    """Return (UCI_LimitStrength, UCI_Elo); rated games are always uncapped."""
    if rated:
        return False, 3000
    return (True, max(100, min(3000, int(requested_elo)))) if requested_elo != 3000 else (False, 3000)
