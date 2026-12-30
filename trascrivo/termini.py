"""
La versione di «Privacy e termini» (web/privacy.html), con la stessa versione. Cambiandola, chi ha già un account deve
accettare di nuovo prima di continuare. L'admin no: è lui il titolare.
"""

VERSIONE = "2026-12-30.2"


def da_accettare(utente: dict) -> bool:
    return utente["ruolo"] != "admin" and utente["termini"] != VERSIONE
