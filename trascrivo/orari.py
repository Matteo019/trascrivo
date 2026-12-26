"""Ore in cui non si può entrare: chi è già collegato continua, i nuovi accessi aspettano."""

import datetime as dt
from zoneinfo import ZoneInfo

ROMA = ZoneInfo("Europe/Rome")


def riapertura(chiusi: tuple[int, int] | None, adesso: dt.datetime | None = None) -> dt.datetime | None:
    """Quando si potrà di nuovo entrare, o None se adesso è aperto. `chiusi` = (dalle, alle), anche oltre mezzanotte."""
    if not chiusi:
        return None
    dalle, alle = chiusi
    ora = (adesso or dt.datetime.now(dt.UTC)).astimezone(ROMA)
    if not (dalle <= ora.hour < alle if dalle < alle else ora.hour >= dalle or ora.hour < alle):
        return None
    fine = ora.replace(hour=alle % 24, minute=0, second=0, microsecond=0, fold=0)
    return fine if fine > ora else fine + dt.timedelta(days=1)


def stato(chiusi: tuple[int, int] | None, adesso: dt.datetime | None = None) -> dict:
    """Quello che la pagina di accesso mostra a chi arriva quando è chiuso."""
    adesso = adesso or dt.datetime.now(dt.UTC)
    fine = riapertura(chiusi, adesso)
    if fine is None:
        return {"aperti": True}
    # in UTC: la notte del cambio dell'ora dura un'ora in più o in meno
    return {"aperti": False, "riapre": f"{fine.hour}:{fine.minute:02d}",
            "mancano_s": round((fine.astimezone(dt.UTC) - adesso).total_seconds()),
            "durata_s": ((chiusi[1] - chiusi[0]) % 24 or 24) * 3600}
