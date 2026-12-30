"""
I testi di un utente solo (DRIVE_UTENTE) stanno su un drive Seafile, e solo lì: ogni testo è un .txt, la cartella è il
progetto, il nome del file è il titolo. La raccolta di quell'utente è l'elenco dei file, e ogni modifica si fa sul file:
non c'è una seconda copia da tenere uguale. Nel database resta una riga senza titolo né testo, per la durata e la data.

Il riassunto di un testo è un altro file, accanto a lui: «Titolo (lavorato).md». Segue la trascrizione quando
da qui la si
rinomina, sposta o elimina.

La chiave vale per una libreria e basta, sta solo sul server e non va mai a un altro sito.
"""

import datetime as dt
import http.client
import json
import logging
import re
import threading
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from urllib.parse import quote, urlencode, urlsplit
from zoneinfo import ZoneInfo

from psycopg_pool import ConnectionPool

from . import formati, repo
from .config import Config

log = logging.getLogger(__name__)
API = "/api/v2.1/via-repo-token"
MEMORIA_MAX = 32 * 2**20         # testi già letti, tenuti in memoria finché il file non cambia
RISPOSTA_MAX = 16 * 2**20
RIASSUNTO = " (lavorato).md"


class ErroreDrive(RuntimeError):
    def __init__(self, motivo: str, stato: int = 0):
        super().__init__(motivo)
        self.stato = stato


def _chiama(cfg: Config, metodo: str, indirizzo: str, corpo: bytes | None = None, tipo: str = "application/json",
            grezzo: bool = False):
    """
    Il JSON della risposta, o i suoi byte. Si parla solo con il drive configurato, anche quando è lui a dare un
    indirizzo, senza seguire rimandi.
    """
    base, u = urlsplit(cfg.drive_indirizzo), urlsplit(indirizzo)
    if (u.scheme, u.netloc) != (base.scheme, base.netloc):
        raise ErroreDrive("indirizzo di un altro sito")
    classe = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    connessione = classe(u.netloc, timeout=15)
    intestazioni = {"User-Agent": "trascrivo"}
    if u.path.startswith(API):
        intestazioni |= {"Authorization": f"Bearer {cfg.drive_chiave}", "Accept": "application/json"}
    if corpo is not None:
        intestazioni["Content-Type"] = tipo
    try:
        connessione.request(metodo, quote(u.path, safe="/%:@!$&'()*+,;=~") + (f"?{u.query}" if u.query else ""),
                            corpo, intestazioni)
        risposta = connessione.getresponse()
        dati = risposta.read(RISPOSTA_MAX + 1)
        if risposta.status != 200:
            raise ErroreDrive(f"risposta {risposta.status}", risposta.status)
        if len(dati) > RISPOSTA_MAX:
            raise ErroreDrive("risposta troppo lunga")
        return dati if grezzo else json.loads(dati)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise ErroreDrive(type(exc).__name__) from None
    finally:
        connessione.close()


def _api(cfg: Config, metodo: str, cosa: str, dati: dict | None = None, **domanda):
    return _chiama(cfg, metodo, f"{cfg.drive_indirizzo}{API}/{cosa}/?{urlencode(domanda)}",
                   json.dumps(dati).encode() if dati is not None else None)


def libreria(cfg: Config) -> str:
    """Il nome della libreria: serve a controllare la chiave quando la si imposta."""
    return _api(cfg, "GET", "repo-info")["repo_name"]


def _pulito(dati: bytes) -> str:
    """Un file si può scrivere con qualunque programma: a capo di Windows, BOM, caratteri che non si vedono."""
    try:
        testo = dati.decode("utf-8-sig")
    except UnicodeDecodeError:
        testo = dati.decode("cp1252", "replace")
    testo = testo.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in testo if c in "\n\t" or ord(c) >= 32)


class Drive:
    def __init__(self, pool: ConnectionPool, cfg: Config):
        self.pool, self.cfg = pool, cfg
        self._letti: OrderedDict[str, str] = OrderedDict()
        self._fili = threading.Lock()

    def di(self, utente: dict) -> bool:
        return bool(self.cfg.drive_chiave) and utente["email"] == self.cfg.drive_utente

    # --- file ---------------------------------------------------------------

    def _elenco(self) -> tuple[dict[str, dict], set[str], dict[str, str]]:
        """
        I .txt della libreria, per percorso, le cartelle e i riassunti (percorso e ID). Si guarda anche dentro le
        cartelle, ma non più giù, tranne che per le materie («ITS/Reti»).
        """
        file, cartelle, riassunti = {}, set(), {}
        for v in _api(self.cfg, "GET", "dir", path="/", recursive="1")["dirent_list"]:
            sopra = v["parent_dir"].strip("/")
            if "/" in sopra.removeprefix(formati.ITS):
                continue
            if v["type"] == "dir":
                if sopra in ("", formati.ITS[:-1]):
                    cartelle.add(f"{sopra}/{v['name']}".lstrip("/"))
            elif v["size"] > formati.TESTO_MAX:
                continue
            elif v["name"].endswith(RIASSUNTO):
                riassunti[f"{sopra}/{v['name']}".lstrip("/")] = v["id"]
            elif v["name"].lower().endswith(".txt"):
                file[f"{sopra}/{v['name']}".lstrip("/")] = {
                    "id": v["id"], "cartella": sopra, "titolo": v["name"][:-4], "dimensione": v["size"],
                    "quando": dt.datetime.fromisoformat(v["mtime"])}
        return file, cartelle, riassunti

    def _leggi(self, percorso: str, file_id: str) -> str:
        """Il contenuto: `file_id` cambia con lui, quindi quello già letto non può essere vecchio."""
        with self._fili:
            if file_id in self._letti:
                self._letti.move_to_end(file_id)
                return self._letti[file_id]
        indirizzo = _api(self.cfg, "GET", "download-link", path=f"/{percorso}")
        testo = _pulito(_chiama(self.cfg, "GET", indirizzo, grezzo=True))
        with self._fili:
            self._letti[file_id] = testo
            while sum(map(len, self._letti.values())) > MEMORIA_MAX and len(self._letti) > 1:
                self._letti.popitem(last=False)
        return testo

    def _leggi_tutti(self, file: list[tuple[str, str]]) -> list[str]:
        with ThreadPoolExecutor(6) as insieme:
            return list(insieme.map(lambda f: self._leggi(*f), file))

    def _scrivi(self, cartella: str, nome: str, testo: str, sostituisci: bool) -> tuple[str, str]:
        """Percorso e ID del file. Se non si sostituisce e il nome è già preso, il drive ne sceglie uno vicino."""
        if re.search(r'["\\\r\n]', cartella + nome):
            raise ErroreDrive("nome non valido")
        si = "1" if sostituisci else "0"
        indirizzo = _api(self.cfg, "GET", "upload-link", path="/", replace=si)
        confine = uuid.uuid4().hex
        campi = {"parent_dir": "/", "relative_path": cartella, "replace": si}
        corpo = "".join(f'--{confine}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                        for k, v in campi.items())
        corpo += (f'--{confine}\r\nContent-Disposition: form-data; name="file"; filename="{nome}"\r\n'
                  f"Content-Type: text/plain; charset=utf-8\r\n\r\n{testo}\r\n--{confine}--\r\n")
        [fatto] = _chiama(self.cfg, "POST", f"{indirizzo}{'&' if '?' in indirizzo else '?'}ret-json=1",
                          corpo.encode(), f"multipart/form-data; boundary={confine}")
        return f"{cartella}/{fatto['name']}".lstrip("/"), fatto["id"]

    def _togli(self, percorso: str):
        cartella, _, nome = percorso.rpartition("/")
        _api(self.cfg, "DELETE", "batch-delete-item", {"parent_dir": f"/{cartella}", "dirents": [nome]})

    # --- la raccolta ---------------------------------------------------------

    @contextmanager
    def _da_solo(self):
        """Pagina e worker non toccano il drive insieme: un file appena messo non si scambia per uno nuovo."""
        with self.pool.connection() as c, c.transaction():
            repo.blocca_drive(c)
            yield c

    def _allinea(self, c, utente: dict) -> tuple[list[dict], set[str]]:
        """
        Le righe del database seguono i file, mai il contrario: chi ha cambiato nome o cartella si ritrova dal
        contenuto, chi non c'è più sparisce, chi è stato aggiunto dal drive entra nella raccolta.
        """
        file, cartelle, riassunti = self._elenco()
        progetti = {}
        for p in repo.progetti_in(c, utente):
            progetti.setdefault(formati.nome_cartella(p["nome"]), p["id"])
        liberi, coppie, spariti = dict(file), [], []
        for r in repo.righe_drive(c, utente):
            if r["drive_percorso"] in liberi:
                coppie.append((r, r["drive_percorso"], liberi.pop(r["drive_percorso"])))
            else:
                spariti.append(r)
        for r in spariti:
            nuovo = next((p for p, f in liberi.items() if f["id"] == r["drive_id"]), None)
            if nuovo is None:
                repo.togli_riga_drive(c, r["id"])
            else:
                coppie.append((r, nuovo, liberi.pop(nuovo)))
        coppie += [(None, p, f) for p, f in liberi.items()]

        cambiati = [(p, f["id"]) for r, p, f in coppie if r is None or r["drive_id"] != f["id"]]
        parole = dict(zip(cambiati, map(formati.conta_parole, self._leggi_tutti(cambiati)), strict=True))
        righe = []
        for r, p, f in coppie:
            cartella = f["cartella"]
            if cartella and cartella not in progetti:
                progetti[cartella] = repo.progetto_in(c, utente, cartella)
            r = repo.segna_riga_drive(c, utente, r, p, f["id"], progetti.get(cartella),
                                      parole.get((p, f["id"])), f["quando"])
            righe.append({**r, "titolo": f["titolo"], "dimensione": f["dimensione"], "cartella": cartella})
        self._allinea_riassunti(c, utente, righe, riassunti)
        return sorted(righe, key=lambda r: r["creato_il"], reverse=True), cartelle

    @staticmethod
    def _allinea_riassunti(c, utente: dict, righe: list[dict], riassunti: dict[str, str]):
        """Ogni riassunto si ritrova da dov'era, dal contenuto se dal drive l'hanno spostato, o dal nome del testo."""
        lavori = repo.lavorazioni_in(c, utente)
        per_id = {i: p for p, i in riassunti.items()}
        for r in righe:
            lavoro = lavori.get(r["id"]) or {"stato": None, "riassunto": None, "riassunto_id": None}
            prima = (lavoro["riassunto"], lavoro["riassunto_id"])
            accanto = f"{r['cartella']}/{r['titolo']}{RIASSUNTO}".lstrip("/")
            dove = next((p for p in (prima[0], per_id.get(prima[1]), accanto) if p in riassunti), None)
            adesso = (dove, riassunti.get(dove))
            if adesso != prima:
                repo.segna_riassunto(c, r["id"], *adesso)
            r["riassunto"], r["riassunto_id"] = adesso
            r["lavorazione"] = "fatto" if dove else lavoro["stato"]

    def _scelte(self, c, utente: dict, ids: list) -> tuple[list[dict], set[str]]:
        voluti = set(map(str, ids))
        righe, cartelle = self._allinea(c, utente)
        return [r for r in righe if str(r["id"]) in voluti], cartelle

    def testi(self, utente: dict) -> list[dict]:
        campi = ("id", "titolo", "progetto_id", "creato_il", "durata_s", "lingua", "parole", "dimensione",
                 "lavorazione")
        with self._da_solo() as c:
            righe, _ = self._allinea(c, utente)
        return [{**{k: r[k] for k in campi}, "ha_riassunto": bool(r["riassunto"]), "testo_scade_il": None,
                 "sul_drive": True} for r in righe]

    def con_testo(self, utente: dict, ids: list | None = None) -> list[dict]:
        """Come repo.job_con_testo, per più testi. None = tutti."""
        with self._da_solo() as c:
            righe = self._allinea(c, utente)[0] if ids is None else self._scelte(c, utente, ids)[0]
        testi = self._leggi_tutti([(r["drive_percorso"], r["drive_id"]) for r in righe])
        return [{**r, "testo": t, "segmenti": None} for r, t in zip(righe, testi, strict=True)]

    def cerca(self, utente: dict, parole: str) -> list[dict]:
        cercate, trovati = formati.semplice(parole), []
        for r in self.con_testo(utente):
            unito = formati.unito(r["testo"])
            punto = formati.semplice(unito).find(cercate) + 1
            if punto or cercate in formati.semplice(r["titolo"]):
                trovati.append({"id": r["id"], "estratto": repo.estratto(unito, punto) if punto else None})
        return trovati

    def salva(self, utente: dict, job: dict, testo: str) -> bool:
        """False se dal drive il file è cambiato mentre lo si correggeva qui."""
        with self._da_solo() as c:
            righe, _ = self._scelte(c, utente, [job["id"]])
            if not righe or righe[0]["drive_id"] != job["drive_id"]:
                return False
            cartella, _, nome = righe[0]["drive_percorso"].rpartition("/")
            percorso, file_id = self._scrivi(cartella, nome, testo, True)
            repo.segna_riga_drive(c, utente, righe[0], percorso, file_id, righe[0]["progetto_id"],
                                  formati.conta_parole(testo), None)
        return True

    def rinomina(self, utente: dict, job_id, titolo: str) -> dict | None:
        with self._da_solo() as c:
            righe, _ = self._scelte(c, utente, [job_id])
            if not righe:
                return None
            r = righe[0]
            nome = formati.nome_file(titolo, _data(r["creato_il"]))
            if nome != r["titolo"]:
                fatto = _api(self.cfg, "POST", "file", {"operation": "rename", "newname": f"{nome}.txt"},
                             path=f"/{r['drive_percorso']}")
                nome = fatto["obj_name"][:-4]
                self._spostato(c, utente, r, r["cartella"], fatto["obj_name"], r["progetto_id"])
                if r["riassunto"]:
                    fatto = _api(self.cfg, "POST", "file", {"operation": "rename", "newname": f"{nome}{RIASSUNTO}"},
                                 path=f"/{r['riassunto']}")
                    dove = r["riassunto"].rpartition("/")[0]
                    repo.segna_riassunto(c, r["id"], f"{dove}/{fatto['obj_name']}".lstrip("/"), r["riassunto_id"])
        return {"id": r["id"], "titolo": nome}

    def _spostato(self, c, utente: dict, r: dict, cartella: str, nome: str, progetto_id: int | None):
        repo.segna_riga_drive(c, utente, r, f"{cartella}/{nome}".lstrip("/"), r["drive_id"], progetto_id, None, None)

    def _sposta(self, c, utente: dict, righe: list[dict], cartella: str, cartelle: set[str], progetto_id: int | None):
        for manca in (cartella.rpartition("/")[0], cartella) if righe else ():
            if manca and manca not in cartelle:
                _api(self.cfg, "POST", "dir", {"operation": "mkdir"}, path=f"/{manca}")
        for r in righe:
            if r["cartella"] != cartella:
                fatto = _api(self.cfg, "POST", "file", {"operation": "move", "dst_dir": f"/{cartella}"},
                             path=f"/{r['drive_percorso']}")
                self._spostato(c, utente, r, cartella, fatto["obj_name"], progetto_id)
            if r["riassunto"] and r["riassunto"].rpartition("/")[0] != cartella:
                fatto = _api(self.cfg, "POST", "file", {"operation": "move", "dst_dir": f"/{cartella}"},
                             path=f"/{r['riassunto']}")
                repo.segna_riassunto(c, r["id"], f"{cartella}/{fatto['obj_name']}".lstrip("/"), r["riassunto_id"])

    def sposta(self, utente: dict, ids: list, progetto_id: int | None) -> list[dict]:
        with self._da_solo() as c:
            righe, cartelle = self._scelte(c, utente, ids)
            nomi = {p["id"]: p["nome"] for p in repo.progetti_in(c, utente)}
            if progetto_id is not None and progetto_id not in nomi:
                return []
            cartella = formati.nome_cartella(nomi[progetto_id]) if progetto_id is not None else ""
            self._sposta(c, utente, righe, cartella, cartelle, progetto_id)
        return [{"id": r["id"]} for r in righe]

    def elimina(self, utente: dict, ids: list) -> list[dict]:
        """Il file va nel cestino della libreria: da lì il drive lo può ancora ripescare."""
        with self._da_solo() as c:
            righe, _ = self._scelte(c, utente, ids)
            for r in righe:
                self._togli(r["drive_percorso"])
                if r["riassunto"]:
                    self._togli(r["riassunto"])
                repo.togli_riga_drive(c, r["id"])
        return [{"id": r["id"]} for r in righe]

    # --- riassunti: un file accanto alla trascrizione ----------------------------

    def con_riassunto(self, utente: dict, job_id) -> dict | None:
        """La riga di un testo con il suo riassunto, «» se non c'è. None se non c'è il testo."""
        with self._da_solo() as c:
            righe, _ = self._scelte(c, utente, [job_id])
        if not righe:
            return None
        r = righe[0]
        return {**r, "testo_riassunto": self._leggi(r["riassunto"], r["riassunto_id"]) if r["riassunto"] else ""}

    def scrivi_riassunto(self, utente: dict, job_id, testo: str, da_id: str | None) -> bool:
        """`da_id`: il riassunto da cui si è partiti. False se nel frattempo è cambiato, o il testo non c'è più."""
        with self._da_solo() as c:
            righe, _ = self._scelte(c, utente, [job_id])
            if not righe or righe[0]["riassunto_id"] != da_id:
                return False
            r = righe[0]
            percorso = r["riassunto"] or f"{r['cartella']}/{r['titolo']}{RIASSUNTO}".lstrip("/")
            cartella, _, nome = percorso.rpartition("/")
            repo.segna_riassunto(c, r["id"], *self._scrivi(cartella, nome, testo, bool(r["riassunto"])))
        return True

    def metti_in_ordine(self, utente: dict, job_id, titolo: str, argomento: str):
        """Il nome e la cartella scelti dall'agente. Vuoto = resta com'è."""
        if titolo:
            self.rinomina(utente, job_id, titolo)
        if argomento:
            with self.pool.connection() as c:
                nomi = {p["nome"].casefold(): p["id"] for p in repo.progetti_in(c, utente)}
                progetto = nomi.get(argomento.casefold()) or repo.progetto_in(c, utente, argomento)
            self.sposta(utente, [job_id], progetto)

    # --- progetti: sono le cartelle -------------------------------------------

    def rinomina_cartella(self, utente: dict, prima: str, dopo: str):
        prima, dopo = (formati.nome_cartella(n) for n in (prima, dopo))
        if prima == dopo:
            return
        with self._da_solo() as c:
            if prima in self._elenco()[1]:
                _api(self.cfg, "POST", "dir", {"operation": "rename", "newname": dopo.rpartition("/")[2]},
                     path=f"/{prima}")
                repo.cartella_rinominata(c, utente, prima, dopo)

    def svuota_cartella(self, utente: dict, nome: str):
        """Il progetto si elimina, i testi no: escono dalla cartella, che se resta vuota sparisce."""
        nome = formati.nome_cartella(nome)
        with self._da_solo() as c:
            righe, cartelle = self._allinea(c, utente)
            if nome not in cartelle:
                return
            self._sposta(c, utente, [r for r in righe if r["cartella"] == nome], "", cartelle, None)
            while nome and not _api(self.cfg, "GET", "dir", path=f"/{nome}")["dirent_list"]:
                self._togli(nome)
                nome = nome.rpartition("/")[0]

    # --- lato worker ----------------------------------------------------------

    def porta_uno(self) -> bool | None:
        """
        Una trascrizione appena finita passa dal database al drive. Il testo si toglie da qui solo dopo averlo
        riletto da là. True: portato; None: niente da fare; False: il drive non risponde, si riprova dopo.
        """
        if not self.cfg.drive_chiave or (job := repo.prossimo_per_drive(self.pool, self.cfg.drive_utente)) is None:
            return None
        utente = {"id": job["proprietario_id"]}
        try:
            with self._da_solo() as c:
                cartella = formati.nome_cartella(job["progetto"]) if job["progetto"] else ""
                nome = formati.nome_file(job["titolo"], _data(job["creato_il"]))
                percorso, file_id = self._scrivi(cartella, f"{nome}.txt", job["testo"], False)
                if (self._leggi(percorso, file_id) != _pulito(job["testo"].encode())
                        or not repo.passa_al_drive(c, utente, job, percorso, file_id,
                                                   formati.conta_parole(job["testo"]))):
                    self._togli(percorso)            # arrivato male, o corretto proprio adesso: si rifà
                    return False
        except (ErroreDrive, KeyError, TypeError, ValueError) as exc:
            log.warning("job %s: il testo non è ancora sul drive (%s)", job["id"],
                        exc if isinstance(exc, ErroreDrive) else type(exc).__name__)
            return False
        log.info("job %s: testo sul drive", job["id"])
        return True


def _data(quando: dt.datetime) -> str:
    return f"Trascrizione del {quando.astimezone(ZoneInfo('Europe/Rome')):%Y-%m-%d %H.%M}"
