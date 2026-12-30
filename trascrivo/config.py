"""
Configurazione letta solo dall'ambiente (file .env caricato da Docker Compose).
Si valida tutto all'avvio: un valore sbagliato ferma il servizio con un messaggio chiaro.
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

LINGUE = ("it", "en", "auto")
MODELLI = ("small", "medium", "large-v3-turbo", "large-v3")


class ErroreConfigurazione(RuntimeError):
    pass


def _testo(nome: str, predefinito: str | None = None) -> str:
    valore = os.environ.get(nome, "").strip()
    if valore:
        return valore
    if predefinito is None:
        raise ErroreConfigurazione(f"Manca la variabile {nome} (vedi .env.example).")
    return predefinito


def _intero(nome: str, predefinito: int, minimo: int = 0) -> int:
    grezzo = _testo(nome, str(predefinito))
    try:
        valore = int(grezzo)
    except ValueError:
        raise ErroreConfigurazione(f"{nome} deve essere un numero intero, non «{grezzo}».") from None
    if valore < minimo:
        raise ErroreConfigurazione(f"{nome} deve essere almeno {minimo}.")
    return valore


def _booleano(nome: str, predefinito: bool) -> bool:
    return _testo(nome, "1" if predefinito else "0").lower() in ("1", "true", "si", "sì", "yes")


def _scelta(nome: str, predefinito: str, ammessi: tuple) -> str:
    valore = _testo(nome, predefinito)
    if valore not in ammessi:
        raise ErroreConfigurazione(f"{nome}={valore} non valido: ammessi {', '.join(ammessi)}.")
    return valore


def _ore(nome: str) -> tuple[int, int] | None:
    """Un intervallo di ore, come 0-9. Vuoto = nessuno."""
    grezzo = _testo(nome, "")
    if not grezzo:
        return None
    m = re.fullmatch(r"(\d{1,2})\s*-\s*(\d{1,2})", grezzo)
    if not m or not (0 <= int(m[1]) <= 23 and 0 <= int(m[2]) <= 24) or int(m[1]) == int(m[2]) % 24:
        raise ErroreConfigurazione(f"{nome} deve essere un intervallo di ore come 0-9, non «{grezzo}».")
    return int(m[1]), int(m[2])


@dataclass(frozen=True)
class Config:
    database_url: str
    cartella_dati: Path
    # Whisper
    modello: str
    lingua: str
    thread: int
    beam: int
    normalizza_audio: bool
    # limiti predefiniti per utente (sovrascrivibili per singolo utente)
    max_mb: int
    max_minuti: int
    max_job_giorno: int
    # conservazione
    giorni_conservazione: int
    # web
    cookie_sicuro: bool
    durata_sessione_ore: int
    ip_da_cloudflare: bool = False
    giorni_invito: int = 7
    accessi_chiusi: tuple[int, int] | None = None     # (dalle, alle), ora italiana: in mezzo non si entra
    # dove stanno i testi di un utente, su Seafile; senza chiave restano nel database come quelli degli altri
    drive_indirizzo: str = ""
    drive_chiave: str = field(default="", repr=False)
    drive_utente: str = ""
    # chi gestisce il servizio, per la pagina «Privacy e termini»
    titolare_nome: str = ""
    titolare_contatto: str = ""
    # riassunti e chat con Claude, solo per l'utente del drive: il testo va a un servizio esterno (claude.py)
    agente: bool = False
    agente_modello: str = "sonnet"
    agente_sforzo: str = "low"
    agente_al_giorno: int = 20

    @property
    def cartella_audio(self) -> Path:
        return self.cartella_dati / "audio"

    @property
    def cartella_lavoro(self) -> Path:
        return self.cartella_dati / "lavoro"

    def crea_cartelle(self):
        for c in (self.cartella_audio, self.cartella_lavoro):
            c.mkdir(parents=True, exist_ok=True)


def _drive() -> dict:
    drive = {"drive_indirizzo": _testo("DRIVE_INDIRIZZO", "").rstrip("/"), "drive_chiave": _testo("DRIVE_CHIAVE", ""),
             "drive_utente": _testo("DRIVE_UTENTE", "").lower()}
    if not drive["drive_chiave"]:
        return {}
    if not all(drive.values()) or not re.fullmatch(r"https?://[^/?#@\s]+", drive["drive_indirizzo"]):
        raise ErroreConfigurazione("Con DRIVE_CHIAVE servono anche DRIVE_INDIRIZZO (https://…) e DRIVE_UTENTE.")
    return drive


def carica() -> Config:
    core = os.cpu_count() or 2
    return Config(
        database_url=_testo("DATABASE_URL"),
        cartella_dati=Path(_testo("CARTELLA_DATI", "data")).resolve(),
        modello=_scelta("WHISPER_MODELLO", "large-v3-turbo", MODELLI),
        lingua=_scelta("WHISPER_LINGUA", "it", LINGUE),
        # di solito i logici sono il doppio dei fisici: Whisper rende meglio sui core fisici
        thread=_intero("WHISPER_THREAD", max(1, core // 2), minimo=1),
        beam=_intero("WHISPER_BEAM", 5, minimo=1),
        normalizza_audio=_booleano("AUDIO_NORMALIZZA", True),
        max_mb=_intero("LIMITE_MB", 100, minimo=1),
        max_minuti=_intero("LIMITE_MINUTI", 180, minimo=1),
        max_job_giorno=_intero("LIMITE_JOB_GIORNO", 20, minimo=1),
        titolare_nome=_testo("TITOLARE_NOME", ""),
        titolare_contatto=_testo("TITOLARE_CONTATTO", ""),
        giorni_conservazione=_intero("CONSERVAZIONE_GIORNI", 7, minimo=1),
        cookie_sicuro=_booleano("COOKIE_SICURO", True),
        durata_sessione_ore=_intero("SESSIONE_ORE", 24 * 7, minimo=1),
        ip_da_cloudflare=_booleano("IP_DA_CLOUDFLARE", True),
        giorni_invito=_intero("INVITO_GIORNI", 7, minimo=1),
        accessi_chiusi=_ore("ACCESSI_CHIUSI"),
        **_drive(),
        agente=_booleano("AGENTE", False),
        agente_modello=_testo("AGENTE_MODELLO", "sonnet"),
        agente_sforzo=_scelta("AGENTE_SFORZO", "low", ("low", "medium", "high")),
        agente_al_giorno=_intero("AGENTE_AL_GIORNO", 20, minimo=1),
    )
