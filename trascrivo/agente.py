"""
L'agente: riassume da solo i testi che arrivano sul drive, li mette nella cartella della loro azienda o materia e
risponde nella chat con cui si perfeziona il riassunto. Gira in un processo separato (`python -m trascrivo agente`),
l'unico che ha l'accesso a Claude. L'abbonamento è dell'utente del drive: lavora per lui e, solo quando lo si chiede,
per gli account «lavoro» (lavoro.py), che non ricevono niente dei suoi glossari e non ne lasciano.
Nei log solo ID e numeri: mai testi né titoli.
"""

import logging
import re
import signal
import threading
import time

import psycopg
from psycopg_pool import ConnectionPool

from . import claude, formati, repo
from .config import Config
from .db import CANALE_AGENTE
from .drive import Drive, ErroreDrive
from .lavoro import Archivio
from .pipeline import elenco_termini, termini_glossario

log = logging.getLogger(__name__)
TENTATIVI = 3
PAROLE_MIN = 40                  # sotto non c'è niente da riassumere, a meno che lo si chieda
ATTESA_MINUTI = 30               # limite del piano, rete, token scaduto
RIPROVA_MINUTI = 5
GUARDA_OGNI_S = 600              # ogni quanto si cercano i file messi a mano sul drive
MESSAGGI_MAX = 40                # della chat, riletti a ogni risposta
TERMINI_MAX = 10                 # che un testo può aggiungere al glossario del suo progetto
GLOSSARIO_MAX = 5000             # caratteri, come nella pagina
TERMINE = re.compile(r"\w[\w .+#&/'-]{1,39}")     # niente virgole, che separano, né [?]
VARIE = "Varie"
NON_ORA = "Claude non è al momento disponibile. Riprovare più tardi."
SERVE_ACCESSO = "L'accesso a Claude è scaduto: va rinnovato sul server."
NON_RIUSCITO = "Operazione non riuscita. Riprovare."
DRIVE_FERMO = "Drive non raggiungibile. Riprovare tra qualche minuto."
CAMBIATO = ("Il riassunto è stato modificato sul Drive durante l'elaborazione e non è stato sovrascritto. "
            "Riprovare: verrà utilizzata la versione aggiornata.")


def _cartella(dati: dict, se_ignota: str = "") -> str:
    """L'azienda di cui si parla, oppure «ITS/materia»."""
    if azienda := formati.nome_file(dati["azienda"], "")[:60].strip(". "):
        return azienda
    if dati.get("ambito") == "azienda":
        return se_ignota
    materia = formati.nome_file(dati["materia"], "")[:60].strip(". ")
    return f"{formati.ITS}{materia or VARIE}" if materia or se_ignota else ""


def _spiega(exc: Exception) -> str:
    return (SERVE_ACCESSO if isinstance(exc, claude.ServeAccesso) else NON_ORA if isinstance(exc, claude.NonOra) else
            DRIVE_FERMO if isinstance(exc, ErroreDrive) else NON_RIUSCITO)


class Agente:
    def __init__(self, pool: ConnectionPool, cfg: Config):
        self.pool, self.cfg, self.disco = pool, cfg, Drive(pool, cfg)
        self.qui = Archivio(pool)
        self.fermati = threading.Event()

    def _utente(self) -> dict | None:
        return repo.utente_per_email(self.pool, self.cfg.drive_utente)

    def _posto(self, utente: dict) -> Drive | Archivio:
        return self.disco if self.disco.di(utente) else self.qui

    def riassumi_uno(self) -> bool:
        """Il prossimo testo da riassumere. True se ne ha preso uno."""
        lavoro = repo.prendi_riassunto(self.pool, self.cfg.drive_utente, self.cfg.agente_al_giorno)
        if lavoro is None:
            return False
        jid = lavoro["job_id"]
        try:
            stato, uso = self._riassumi(repo.proprietario(self.pool, jid), jid, lavoro["chiesto"])
            repo.riassunto_concluso(self.pool, jid, stato, NON_RIUSCITO if stato == "saltato" else "")
            log.info("testo %s: riassunto %s (%s)", jid, stato, uso)
        except (claude.NonOra, ErroreDrive) as exc:
            minuti = ATTESA_MINUTI if isinstance(exc, claude.NonOra) else RIPROVA_MINUTI
            repo.riassunto_rimandato(self.pool, jid, minuti, False, _spiega(exc))
            log.warning("testo %s: riassunto rimandato (%s)", jid, exc)
        except Exception as exc:  # noqa: BLE001 — un testo che non riesce non ferma gli altri
            motivo = exc if isinstance(exc, claude.ErroreClaude) else type(exc).__name__
            log.warning("testo %s: riassunto non riuscito, tentativo %d (%s)", jid, lavoro["tentativi"] + 1, motivo)
            if lavoro["tentativi"] + 1 >= TENTATIVI:
                repo.riassunto_concluso(self.pool, jid, "errore", NON_RIUSCITO)
            else:
                repo.riassunto_rimandato(self.pool, jid, RIPROVA_MINUTI, True, NON_RIUSCITO)
        return True

    def _riassumi(self, utente: dict, jid, chiesto: bool) -> tuple[str, str]:
        if utente is None:
            return "saltato", "non c'è più"
        posto = self._posto(utente)
        r = posto.con_riassunto(utente, jid)
        trovati = posto.con_testo(utente, [jid])
        if r is None or not trovati:
            return "saltato", "non c'è più"
        if r["riassunto"]:
            return "fatto", "c'era già"
        testo = trovati[0]["testo"]
        if not testo.strip() or (formati.conta_parole(testo) < PAROLE_MIN and not chiesto):
            return "saltato", "troppo corto"
        cartelle = [p["nome"] for p in repo.progetti_di(self.pool, utente)]
        dati, uso = claude.riassumi(testo, cartelle, self._termini(utente), self.cfg.agente_modello,
                                    self.cfg.agente_sforzo)
        # prima il posto e il nome, poi il file: nasce già accanto alla trascrizione
        posto.metti_in_ordine(utente, jid, formati.titolo_pulito(dati["titolo"]),
                              "" if r["cartella"] else _cartella(dati, claude.AZIENDA_IGNOTA))
        if not posto.scrivi_riassunto(utente, jid, claude.pagina(dati), None):
            return "saltato", "cambiato nel frattempo"
        if not utente["lavoro"]:
            self._impara(jid, dati["glossario"])
        return "fatto", uso

    def _togli_se_vuota(self, utente: dict, jid, cartella: str):
        """La cartella provvisoria sparisce con l'ultimo testo; i suoi termini vanno dove è andato lui."""
        p = next((p for p in repo.progetti_di(self.pool, utente) if p["nome"] == cartella), None)
        if cartella != claude.AZIENDA_IGNOTA or p is None or any(
                t["progetto_id"] == p["id"] for t in self.disco.testi(utente)):
            return
        repo.impara_termini(self.pool, jid, elenco_termini(p["glossario"]), GLOSSARIO_MAX)
        self.disco.svuota_cartella(utente, cartella)
        repo.elimina_progetto(self.pool, utente, p["id"])

    def _termini(self, utente: dict) -> str:
        return termini_glossario([p["glossario"] for p in repo.progetti_di(self.pool, utente)])

    def _impara(self, jid, termini: list[str]):
        """Il glossario si riempie da solo: le prossime registrazioni partono con i nomi già giusti."""
        buoni = [t for t in (" ".join(t.split()) for t in termini) if TERMINE.fullmatch(t)][:TERMINI_MAX]
        nuovi = repo.impara_termini(self.pool, jid, buoni, GLOSSARIO_MAX)
        if nuovi:
            log.info("testo %s: %d termini nuovi nel glossario", jid, len(nuovi))

    def rispondi_uno(self) -> bool:
        """La prossima chat che aspetta una risposta. True se ne ha presa una."""
        lavoro = repo.prendi_chat(self.pool, self.cfg.drive_utente)
        if lavoro is None:
            return False
        jid = lavoro["job_id"]
        try:
            risposta, errore, uso = self._rispondi(repo.proprietario(self.pool, jid), jid)
            repo.chat_risposta(self.pool, jid, risposta, errore)
            log.info("testo %s: risposta in chat (%s)", jid, uso)
        except Exception as exc:  # noqa: BLE001 — l'errore si vede nella chat, l'agente va avanti
            repo.chat_risposta(self.pool, jid, errore=_spiega(exc))
            log.warning("testo %s: chat non riuscita (%s)", jid,
                        exc if isinstance(exc, claude.ErroreClaude | ErroreDrive) else type(exc).__name__)
        return True

    def _rispondi(self, utente: dict, jid) -> tuple[str, str | None, str]:
        if utente is None:
            return "", NON_RIUSCITO, "senza testo"
        posto = self._posto(utente)
        r, trovati = posto.con_riassunto(utente, jid), posto.con_testo(utente, [jid])
        if r is None or not trovati or not r["riassunto"]:
            return "", NON_RIUSCITO, "senza riassunto"
        messaggi = repo.messaggi(self.pool, jid)[-MESSAGGI_MAX:]
        dati, uso = claude.rispondi(trovati[0]["testo"], r["testo_riassunto"], messaggi, self._termini(utente),
                                    [p["nome"] for p in repo.progetti_di(self.pool, utente)], r["cartella"],
                                    self.cfg.agente_modello, self.cfg.agente_sforzo)
        nuovo = dati["documento"].strip()
        # la prima volta si fanno solo domande: niente cambia prima che la persona abbia scritto
        if nuovo and nuovo != r["testo_riassunto"].strip() and any(m["chi"] == "utente" for m in messaggi):
            if not posto.scrivi_riassunto(utente, jid, f"{nuovo}\n", r["riassunto_id"]):
                return "", CAMBIATO, uso
        risposto = bool(messaggi) and messaggi[-1]["chi"] == "utente"
        if risposto and utente["lavoro"]:              # un giro solo: altre domande non avrebbero risposta
            return dati["messaggio"].strip() or "Fatto, ho corretto il riassunto.", None, uso
        if risposto:
            if cartella := _cartella(dati):
                self.disco.metti_in_ordine(utente, jid, "", cartella)
                self._togli_se_vuota(utente, jid, r["cartella"])
            self._impara(jid, dati["glossario"])
        domande = [d.strip() for d in dati["domande"] if d.strip()][:5]
        testo = "\n\n".join(filter(None, (dati["messaggio"].strip(),
                                          "\n".join(f"{n}. {d}" for n, d in enumerate(domande, 1)))))
        return testo or "Nessun chiarimento necessario.", None, uso

    # --- ciclo ------------------------------------------------------------------

    def _ripeti(self, lavora, ogni_tanto=None):
        """Lavora finché c'è da fare, poi aspetta una notifica (o 15 s, per sicurezza)."""
        guardato = -GUARDA_OGNI_S
        while not self.fermati.is_set():
            try:
                with psycopg.connect(self.cfg.database_url, autocommit=True) as ascolto:
                    ascolto.execute(f"LISTEN {CANALE_AGENTE}")
                    while not self.fermati.is_set():
                        if ogni_tanto and time.monotonic() - guardato >= GUARDA_OGNI_S:
                            guardato = time.monotonic()
                            ogni_tanto()
                        if lavora():
                            continue
                        for _ in ascolto.notifies(timeout=15, stop_after=1):
                            pass
            except (psycopg.Error, OSError) as exc:
                log.warning("database: %s", type(exc).__name__)
                self.fermati.wait(5)

    def _guarda_il_drive(self):
        """Allineando la raccolta, i file messi a mano sul drive entrano tra quelli da riassumere."""
        try:
            if utente := self._utente():
                self.disco.testi(utente)
        except ErroreDrive as exc:
            log.warning("drive: %s", exc)

    def ciclo(self):
        repo.riprendi_lavorazioni(self.pool)
        # la chat ha un filo suo: chi aspetta una risposta non sta dietro a un riassunto lungo
        threading.Thread(target=self._ripeti, args=(self.rispondi_uno,), daemon=True).start()
        self._ripeti(self.riassumi_uno, self._guarda_il_drive)


def main(cfg: Config, pool: ConnectionPool):
    a = Agente(pool, cfg)

    def ferma(*_):
        a.fermati.set()
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, ferma)
    log.info("agente pronto: %s, effort %s", cfg.agente_modello, cfg.agente_sforzo)
    a.ciclo()
