"""
Copia dei testi finiti su un drive Seafile, per un utente solo (DRIVE_UTENTE). La chiave vale per una libreria e
basta. Ogni testo è un .txt, nella cartella del suo progetto se ne ha uno, e si aggiorna quando cambia.
Le copie non si cancellano mai da qui: restano anche quando il testo scade o viene eliminato.
"""

import http.client
import json
import logging
import re
import uuid
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from psycopg_pool import ConnectionPool

from . import formati, repo
from .config import Config

log = logging.getLogger(__name__)
API = "/api/v2.1/via-repo-token"


class ErroreDrive(RuntimeError):
    pass


def _chiama(cfg: Config, metodo: str, indirizzo: str, corpo: bytes | None = None, tipo: str = "application/json"):
    """Il JSON della risposta. Si parla solo con il drive configurato, anche quando è lui a dare un indirizzo."""
    base, u = urlsplit(cfg.drive_indirizzo), urlsplit(indirizzo)
    if (u.scheme, u.netloc) != (base.scheme, base.netloc):
        raise ErroreDrive("indirizzo di un altro sito")
    classe = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    connessione = classe(u.netloc, timeout=30)
    try:
        intestazioni = {"Authorization": f"Bearer {cfg.drive_chiave}", "Accept": "application/json",
                        "User-Agent": "trascrivo"}
        if corpo is not None:
            intestazioni["Content-Type"] = tipo
        connessione.request(metodo, u.path + (f"?{u.query}" if u.query else ""), corpo, intestazioni)
        risposta = connessione.getresponse()
        dati = risposta.read()
    finally:
        connessione.close()
    if risposta.status != 200:
        raise ErroreDrive(f"risposta {risposta.status}")
    return json.loads(dati)


def _carica(cfg: Config, cartella: str, nome: str, testo: str, sostituisci: bool) -> str:
    """Il nome che il drive ha dato al file: se ce n'era già uno uguale di qualcun altro ne sceglie uno diverso."""
    si = "1" if sostituisci else "0"
    indirizzo = _chiama(cfg, "GET", f"{cfg.drive_indirizzo}{API}/upload-link/?path=/&replace={si}")
    confine = uuid.uuid4().hex
    campi = {"parent_dir": "/", "relative_path": cartella, "replace": si}
    corpo = "".join(f'--{confine}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                    for k, v in campi.items())
    corpo += (f'--{confine}\r\nContent-Disposition: form-data; name="file"; filename="{nome}"\r\n'
              f"Content-Type: text/plain; charset=utf-8\r\n\r\n{testo}\r\n--{confine}--\r\n")
    separatore = "&" if "?" in indirizzo else "?"
    [file] = _chiama(cfg, "POST", f"{indirizzo}{separatore}ret-json=1", corpo.encode(),
                     f"multipart/form-data; boundary={confine}")
    return file["name"]


def _togli(cfg: Config, percorso: str):
    cartella, _, nome = percorso.rpartition("/")
    _chiama(cfg, "DELETE", f"{cfg.drive_indirizzo}{API}/batch-delete-item/",
            json.dumps({"parent_dir": f"/{cartella}", "dirents": [nome]}).encode())


def _dove(job: dict) -> tuple[str, str]:
    """Cartella e nome senza estensione."""
    quando = job["creato_il"].astimezone(ZoneInfo("Europe/Rome"))
    return (formati.nome_file(job["progetto"], "Progetto") if job["progetto"] else "",
            formati.nome_file(job["titolo"], f"Trascrizione del {quando:%Y-%m-%d %H.%M}"))


def copia(cfg: Config, job: dict) -> str:
    """Mette o aggiorna la copia di un testo. Restituisce dove sta adesso."""
    cartella, nome = _dove(job)
    vecchio = job["drive_percorso"]
    if vecchio:
        prima, _, file = vecchio.rpartition("/")
        if prima == cartella and re.fullmatch(re.escape(nome) + r"( \(\d+\))?\.txt", file):
            return f"{cartella}/{_carica(cfg, cartella, file, job['testo'], True)}".lstrip("/")
    nuovo = f"{cartella}/{_carica(cfg, cartella, f'{nome}.txt', job['testo'], False)}".lstrip("/")
    if vecchio:                             # titolo o progetto cambiati: la copia di prima è di troppo
        try:
            _togli(cfg, vecchio)
        except (ErroreDrive, OSError, ValueError) as exc:
            log.warning("job %s: la copia vecchia è rimasta sul drive (%s)", job["id"], type(exc).__name__)
    return nuovo


def aggiorna(pool: ConnectionPool, cfg: Config) -> bool | None:
    """Un testo alla volta. True: copiato; None: niente da fare; False: il drive non risponde, si riprova dopo."""
    if not cfg.drive_chiave:
        return None
    job = repo.prossimo_per_drive(pool, cfg.drive_utente)
    if job is None:
        return None
    try:
        percorso = copia(cfg, job)
    except (ErroreDrive, OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as exc:
        log.warning("job %s: copia sul drive non riuscita (%s)", job["id"],
                    exc if isinstance(exc, ErroreDrive) else type(exc).__name__)
        return False
    repo.copiato_sul_drive(pool, job, percorso)
    log.info("job %s: copiato sul drive", job["id"])
    return True


def libreria(cfg: Config) -> str:
    """Il nome della libreria: serve a controllare la chiave quando la si imposta."""
    return _chiama(cfg, "GET", f"{cfg.drive_indirizzo}{API}/repo-info/")["repo_name"]
