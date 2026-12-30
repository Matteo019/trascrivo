"""API e pagine del servizio. `crea_app` riceve configurazione e pool: i test ne passano di propri."""

import datetime as dt
import ipaddress
import json
import logging
import mimetypes
import uuid
from pathlib import Path
from urllib.parse import unquote, urlsplit

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from psycopg import DataError
from psycopg.errors import UniqueViolation
from psycopg_pool import ConnectionPool
from starlette.requests import ClientDisconnect

from . import audio, avvisi, drive, formati, lavoro, orari, pdf, pipeline, repo, sicurezza, termini
from .config import LINGUE, Config
from .worker import elimina_audio, file_job

mimetypes.add_type("font/woff2", ".woff2")          # Python 3.12 non lo conosce

log = logging.getLogger(__name__)
CARTELLA_WEB = Path(__file__).resolve().parent.parent / "web"
METODI_SICURI = {"GET", "HEAD", "OPTIONS"}
NON_TROVATO = "Non trovato."
SENZA_PROGETTO = "Progetto non trovato."
DOPPIONE = "Esiste già un progetto con questo nome."
# rate limiting dei tentativi falliti (accesso e cambio password)
FINESTRA_MINUTI = 15
MAX_PER_EMAIL = 5
MAX_PER_IP = 20
CORPO_MAX = 2**16              # byte di una richiesta qualsiasi; audio e testi hanno limiti loro
CORREZIONE_MAX = 4 * 2**20     # byte di un testo corretto nella pagina, scritto in JSON
SELEZIONE_MAX = 1000           # testi in una sola operazione sulla raccolta
TOLLERANZA_S = 30              # una registrazione si ferma da sola al limite, ma può finire qualche istante dopo
# niente script, stili o risorse esterne né inline: tutto dal servizio stesso
CARICAMENTI_MAX = 10             # file mandati a pezzi e lasciati a metà, per utente
MESSAGGIO_MAX = 4000             # caratteri di un messaggio a Claude
DA_ACCETTARE = "È necessario accettare l'informativa privacy e i termini d'uso: ricaricare la pagina."
SENZA_TERMINI = {"/api/io", "/api/termini"}      # quello che può fare chi non li ha ancora accettati
CORRETTO_ALTROVE = ("Il testo è stato modificato anche da un altro dispositivo. Copiare le modifiche, "
                    "quindi ricaricare la pagina.")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "media-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class LimiteCorpo:
    """
    Ferma le richieste troppo grandi mentre arrivano, prima che finiscano in memoria: vale anche per la pagina di
    accesso, aperta a tutti. Si contano i byte perché dal tunnel spesso non arriva Content-Length.
    Audio e correzioni sono più lunghi: li legge chi li gestisce, e solo dopo aver controllato chi è.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        letti = 0

        async def conta():
            nonlocal letti
            messaggio = await receive()
            letti += len(messaggio.get("body", b""))
            if letti > CORPO_MAX:
                raise HTTPException(413, "Richiesta troppo grande.")
            return messaggio

        percorso = scope.get("path", "")
        lungo = percorso == "/api/job" or (
            percorso.startswith("/api/job/") and percorso.endswith("/testo"))
        await self.app(scope, receive if lungo or scope["type"] != "http" else conta, send)


async def leggi_corpo(request: Request, massimo: int, troppo: str) -> bytes:
    dati = bytearray()
    async for pezzo in request.stream():
        dati += pezzo
        if len(dati) > massimo:
            raise HTTPException(413, troppo)
    return bytes(dati)


def crea_app(cfg: Config, pool: ConnectionPool) -> FastAPI:
    app = FastAPI(title="trascrivo", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(LimiteCorpo)
    nome_cookie = "__Host-sessione" if cfg.cookie_sicuro else "sessione"
    archivio = lavoro.Archivio(pool)
    disco = drive.Drive(pool, cfg)         # i testi di un utente solo: gli altri li hanno nel database

    # --- autenticazione -----------------------------------------------------

    def utente_corrente(request: Request) -> dict:
        token = request.cookies.get(nome_cookie)
        utente = repo.utente_da_sessione(pool, sicurezza.impronta(token)) if token else None
        if utente is None:
            raise HTTPException(401, "Accesso richiesto.")
        if request.method not in METODI_SICURI and not sicurezza.stesso_token(
                request.headers.get("x-csrf", ""), utente["csrf"]):
            raise HTTPException(403, "Richiesta non valida (CSRF): ricaricare la pagina.")
        if termini.da_accettare(utente) and request.url.path not in SENZA_TERMINI:
            raise HTTPException(403, DA_ACCETTARE)
        return utente

    def stessa_origine(request: Request):
        """Login e logout senza sessione CSRF: si accettano solo dalla pagina del servizio."""
        origine = request.headers.get("origin")
        if origine is not None and urlsplit(origine).netloc != request.headers.get("host"):
            raise HTTPException(403, "Richiesta da un altro sito.")

    def limiti(utente: dict) -> dict:
        return {"max_mb": utente["max_mb"] or cfg.max_mb,
                "max_minuti": utente["max_minuti"] or cfg.max_minuti,
                "max_job_giorno": utente["max_job_giorno"] or (
                    min(lavoro.JOB_GIORNO, cfg.max_job_giorno) if utente["lavoro"] else cfg.max_job_giorno)}

    def ip_cliente(request: Request) -> str:
        """Dietro il tunnel l'IP vero è in CF-Connecting-IP; lo si accetta solo se arriva da una rete privata
        (il container cloudflared), mai da un client che si inventa l'intestazione, e solo se è un indirizzo
        scritto bene: finisce anche nei log."""
        diretto = request.client.host if request.client else ""
        da_cf = request.headers.get("cf-connecting-ip", "").strip().partition("%")[0]
        if cfg.ip_da_cloudflare and da_cf:
            try:
                if ipaddress.ip_address(diretto).is_private:
                    return str(ipaddress.ip_address(da_cf))
            except ValueError:
                pass
        return diretto

    def controlla_tentativi(request: Request, email: str) -> tuple[str, str]:
        chiave_ip = "ip:" + sicurezza.impronta(ip_cliente(request))
        chiave_email = "email:" + sicurezza.impronta(email.strip().lower())
        if (repo.tentativi_recenti(pool, chiave_email, FINESTRA_MINUTI) >= MAX_PER_EMAIL
                or repo.tentativi_recenti(pool, chiave_ip, FINESTRA_MINUTI) >= MAX_PER_IP):
            log.warning("accesso non riuscito da %s (bloccato, troppi tentativi)", ip_cliente(request))
            raise HTTPException(429, f"Numero massimo di tentativi raggiunto. Riprovare tra {FINESTRA_MINUTI} minuti.")
        return chiave_ip, chiave_email

    def apri_sessione(response: Response, utente_id: int):
        token, csrf = sicurezza.nuovo_token(), sicurezza.nuovo_token()
        repo.crea_sessione(pool, sicurezza.impronta(token), utente_id, csrf, cfg.durata_sessione_ore)
        response.set_cookie(nome_cookie, token, max_age=cfg.durata_sessione_ore * 3600, path="/",
                            secure=cfg.cookie_sicuro, httponly=True, samesite="strict")

    def password_valida(password: str) -> str:
        if len(password) < sicurezza.PASSWORD_MIN:
            raise HTTPException(400, f"La password deve avere almeno {sicurezza.PASSWORD_MIN} caratteri.")
        if len(password) > 256:
            raise HTTPException(400, "Password troppo lunga.")
        return password

    def accessi_aperti(request: Request):
        """Di notte non si entra, nemmeno con la password giusta. Si controlla prima di ogni altro lavoro."""
        stato = orari.stato(cfg.accessi_chiusi)
        if not stato["aperti"]:
            log.warning("accesso di notte rifiutato da %s", ip_cliente(request))
            raise HTTPException(403, "Accesso non disponibile in questa fascia oraria. "
                                     f"Riapertura alle {stato['riapre']}.")

    @app.get("/api/accessi")
    def accessi():
        return orari.stato(cfg.accessi_chiusi)

    @app.post("/api/accesso", dependencies=[Depends(stessa_origine), Depends(accessi_aperti)])
    def accesso(request: Request, response: Response, dati: dict = Body(...)):
        email, password = str(dati.get("email", ""))[:320], str(dati.get("password", ""))[:256]
        chiave_ip, chiave_email = controlla_tentativi(request, email)
        utente = repo.utente_per_email(pool, email) if email else None
        valida = sicurezza.verifica_password(utente["hash_password"] if utente else None, password)
        if not (utente and valida and utente["attivo"]):
            repo.registra_tentativo(pool, chiave_ip, chiave_email)
            # mai l'email. L'indirizzo sì, ed è l'unico nei log: queste righe le legge il report di sicurezza del server
            log.warning("accesso non riuscito da %s", ip_cliente(request))
            raise HTTPException(401, "Email o password non corrette.")
        repo.azzera_tentativi(pool, chiave_email)
        if sicurezza.da_aggiornare(utente["hash_password"]):
            repo.aggiorna_hash(pool, utente["id"], sicurezza.hash_password(password))
        apri_sessione(response, utente["id"])
        log.info("utente %s: entrato", utente["id"])
        return {"ok": True}

    @app.post("/api/uscita", dependencies=[Depends(stessa_origine)])
    def uscita(request: Request, response: Response):
        token = request.cookies.get(nome_cookie)
        if token:
            repo.elimina_sessione(pool, sicurezza.impronta(token))
            log.info("uscita chiesta dall'utente")
        response.delete_cookie(nome_cookie, path="/", secure=cfg.cookie_sicuro, httponly=True, samesite="strict")
        return {"ok": True}

    @app.post("/api/password")
    def cambia_password(request: Request, dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        chiave_ip, chiave_email = controlla_tentativi(request, utente["email"])
        completo = repo.utente_per_email(pool, utente["email"])
        if not sicurezza.verifica_password(completo["hash_password"], str(dati.get("attuale", ""))[:256]):
            repo.registra_tentativo(pool, chiave_ip, chiave_email)
            raise HTTPException(400, "La password attuale non è corretta.")
        repo.aggiorna_hash(pool, utente["id"], sicurezza.hash_password(password_valida(str(dati.get("nuova", "")))))
        # chi era entrato con la password vecchia, da un altro dispositivo, resta fuori
        repo.chiudi_altre_sessioni(pool, utente["id"], sicurezza.impronta(request.cookies[nome_cookie]))
        return {"ok": True}

    def accettati(dati: dict) -> str:
        """La versione che la persona aveva davanti: se intanto è cambiata, deve leggere quella nuova."""
        if dati.get("termini") != termini.VERSIONE:
            raise HTTPException(400, "Per proseguire è necessario accettare l'informativa privacy e i termini d'uso. "
                                     "Se già accettati, ricaricare la pagina: i documenti sono stati aggiornati.")
        return termini.VERSIONE

    @app.get("/api/informazioni")
    def informazioni():
        return {"nome": cfg.titolare_nome, "contatto": cfg.titolare_contatto, "giorni": cfg.giorni_conservazione}

    @app.post("/api/termini")
    def accetta_termini(dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        repo.accetta_termini(pool, utente["id"], accettati(dati))
        log.info("utente %s: termini accettati", utente["id"])
        return {"ok": True}

    @app.get("/api/invito/{token}")
    def leggi_invito(token: str):
        invito = repo.invito_valido(pool, sicurezza.impronta(token))
        if invito is None:
            raise HTTPException(404, "Invito non valido, già utilizzato o scaduto.")
        return {"email": invito["email"], "termini": termini.VERSIONE}

    @app.post("/api/invito/{token}", dependencies=[Depends(stessa_origine), Depends(accessi_aperti)])
    def accetta_invito(token: str, response: Response, dati: dict = Body(...)):
        leggi_invito(token)                    # l'hash della password è pesante: niente lavoro per inviti inventati
        versione = accettati(dati)
        nome = str(dati.get("nome", "")).strip()[:100]
        hash_pw = sicurezza.hash_password(password_valida(str(dati.get("password", ""))))
        utente = repo.usa_invito(pool, sicurezza.impronta(token), nome, hash_pw, versione)
        if utente is None:
            raise HTTPException(404, "Invito non valido, già utilizzato o scaduto.")
        log.info("invito accettato: utente %s", utente["id"])
        apri_sessione(response, utente["id"])
        return {"ok": True}

    @app.get("/api/io")
    def io(utente: dict = Depends(utente_corrente)):
        repo.segna_uso(pool, utente["id"])
        return {"email": utente["email"], "nome": utente["nome"], "ruolo": utente["ruolo"],
                "csrf": utente["csrf"], "limiti": limiti(utente), "lingue": LINGUE,
                "lingua_predefinita": cfg.lingua,
                "conservazione_giorni": lavoro.GIORNI if utente["lavoro"] else cfg.giorni_conservazione,
                "lavoro": utente["lavoro"], "termini": termini.VERSIONE,
                "da_accettare": termini.da_accettare(utente),
                "drive": disco.di(utente), "agente": con_agente(utente),
                "chiave_avvisi": avvisi.chiave_pubblica(pool)}

    # --- avvisi a fine lavoro ------------------------------------------------

    @app.post("/api/avvisi")
    def attiva_avvisi(request: Request, dati: dict = Body(...), _utente: dict = Depends(utente_corrente)):
        """Il browser manda l'indirizzo a cui svegliarlo: solo quello di un servizio di notifiche vero."""
        endpoint = str(dati.get("endpoint", ""))
        if not avvisi.indirizzo_valido(endpoint):
            raise HTTPException(400, "Servizio di notifiche del browser non supportato.")
        repo.attiva_avvisi(pool, sicurezza.impronta(request.cookies[nome_cookie]), endpoint,
                           f"https://{request.headers.get('host', '')}"[:200])
        return {"ok": True}

    @app.delete("/api/avvisi")
    def spegni_avvisi(request: Request, _utente: dict = Depends(utente_corrente)):
        repo.spegni_avvisi(pool, sicurezza.impronta(request.cookies[nome_cookie]))
        return {"ok": True}

    @app.get("/api/avvisi/ultimo")
    def ultimo(utente: dict = Depends(utente_corrente)):
        """Che cosa scrivere nell'avviso: lo chiede il dispositivo appena si sveglia."""
        return repo.ultimo_finito(pool, utente)

    # --- progetti -----------------------------

    def dati_progetto(dati: dict) -> tuple[str, str]:
        nome = str(dati.get("nome", "")).strip()[:100]
        if not nome:
            raise HTTPException(400, "Il nome del progetto è obbligatorio.")
        return nome, str(dati.get("glossario", ""))[:5000]

    @app.get("/api/progetti")
    def progetti(utente: dict = Depends(utente_corrente)):
        return repo.progetti_di(pool, utente)

    @app.post("/api/progetti")
    def crea_progetto(dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        nome, glossario = dati_progetto(dati)
        riga = repo.crea_progetto(pool, utente, nome, glossario)
        if glossario and glossario != riga["glossario"]:     # c'era già, e quello scritto adesso si perderebbe
            raise HTTPException(409, DOPPIONE)
        return riga

    @app.put("/api/progetti/{progetto_id}")
    def aggiorna_progetto(progetto_id: int, dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        prima = next((p for p in repo.progetti_di(pool, utente) if p["id"] == progetto_id), None)
        if prima is None:
            raise HTTPException(404, NON_TROVATO)
        if disco.di(utente):
            vecchia, nuova = (formati.nome_cartella(n) for n in (prima["nome"], dati_progetto(dati)[0]))
            sotto = any(formati.nome_cartella(p["nome"]).startswith(f"{vecchia}/")
                        for p in repo.progetti_di(pool, utente))
            if vecchia.rpartition("/")[0] != nuova.rpartition("/")[0] or (sotto and vecchia != nuova):
                raise HTTPException(400, "La modifica comporterebbe lo spostamento della cartella: "
                                         "creare un nuovo progetto e trasferirvi i testi.")
        try:
            riga = repo.aggiorna_progetto(pool, utente, progetto_id, *dati_progetto(dati))
        except UniqueViolation:
            raise HTTPException(409, DOPPIONE) from None
        if riga is None:
            raise HTTPException(404, NON_TROVATO)
        if disco.di(utente):
            try:
                disco.rinomina_cartella(utente, prima["nome"], riga["nome"])
            except drive.ErroreDrive:          # la cartella ha ancora il nome di prima: anche il progetto
                repo.aggiorna_progetto(pool, utente, progetto_id, prima["nome"], prima["glossario"])
                raise
        return riga

    @app.delete("/api/progetti/{progetto_id}")
    def elimina_progetto(progetto_id: int, utente: dict = Depends(utente_corrente)):
        if disco.di(utente):
            for p in repo.progetti_di(pool, utente):
                if p["id"] == progetto_id:
                    disco.svuota_cartella(utente, p["nome"])
        if not repo.elimina_progetto(pool, utente, progetto_id):
            raise HTTPException(404, NON_TROVATO)
        return {"ok": True}

    # --- job ----------------------------------------------------------------

    @app.post("/api/job", status_code=201)
    async def carica(request: Request, lingua: str = "", progetto: int | None = None,
                     carico: uuid.UUID | None = None, da: int = 0, totale: int = 0,
                     utente: dict = Depends(utente_corrente)):
        """
        Il corpo della richiesta è il file audio, letto a pezzi con un limite di dimensione. Il titolo arriva
        nell'intestazione X-Titolo (codificata come in un indirizzo): negli indirizzi finirebbe nei log altrui.

        Un file grande arriva a pezzi, perché Cloudflare ferma gli invii oltre i 100 MB: ogni richiesta ha lo stesso
        `carico`, scelto dalla pagina, e dice da che byte parte e quanti sono in tutto. Risponde 202 finché ne
        mancano. Se un pezzo si perde la pagina riparte da dove dice il server (409).
        """
        lim = limiti(utente)
        titolo = formati.titolo_pulito(unquote(request.headers.get("x-titolo", "")))
        lingua = lingua or cfg.lingua
        if lingua not in LINGUE:
            raise HTTPException(400, "Lingua non valida.")
        if await run_in_threadpool(repo.job_creati_oggi, pool, utente) >= lim["max_job_giorno"]:
            raise HTTPException(429, f"Raggiunto il limite di {lim['max_job_giorno']} trascrizioni giornaliere.")
        await run_in_threadpool(repo.controlla_libero, pool, utente)
        massimo = lim["max_mb"] * 2**20
        if max(int(request.headers.get("content-length") or 0), totale) > massimo:
            raise HTTPException(413, f"Il file supera {lim['max_mb']} MB.")

        job_id = uuid.uuid4()
        destinazione = file_job(cfg, job_id)["originale"]
        temporaneo = destinazione.with_suffix(".caricamento")
        if carico is not None:
            # il nome comprende l'utente: un pezzo non può finire nel file di un altro
            temporaneo = cfg.cartella_audio / f"u{utente['id']}-{carico}.caricamento"
            ricevuti = temporaneo.stat().st_size if temporaneo.exists() else 0
            if da != ricevuti:
                return JSONResponse({"detail": "Il caricamento riprende.", "ricevuti": ricevuti}, status_code=409)
            if not ricevuti and len(list(cfg.cartella_audio.glob(f"u{utente['id']}-*"))) >= CARICAMENTI_MAX:
                raise HTTPException(429, "Troppi caricamenti incompleti: riprovare tra un'ora.")
        else:
            da = totale = 0
        scritti, a_meta = da, False
        try:
            with open(temporaneo, "ab" if da else "wb") as f:
                async for pezzo in request.stream():
                    scritti += len(pezzo)
                    if scritti > massimo:
                        raise HTTPException(413, f"Il file supera {lim['max_mb']} MB.")
                    f.write(pezzo)
            if scritti == da or (carico is not None and scritti > totale):
                raise HTTPException(400, "Il file è vuoto." if scritti == 0 else "Caricamento non valido.")
            if scritti < totale:
                a_meta = True
                return JSONResponse({"ricevuti": scritti}, status_code=202)
            try:
                durata = await run_in_threadpool(audio.analizza, temporaneo)
            except audio.AudioNonValido as exc:
                raise HTTPException(415, str(exc)) from None
            if durata > lim["max_minuti"] * 60 + TOLLERANZA_S:
                raise HTTPException(413, f"L'audio supera {lim['max_minuti']} minuti.")
            temporaneo.replace(destinazione)
            try:
                job = await run_in_threadpool(repo.crea_job, pool, utente, job_id, progetto, lingua, cfg.modello,
                                              durata, titolo)
            except repo.Limite:
                destinazione.unlink(missing_ok=True)
                raise
            if job is None:
                destinazione.unlink(missing_ok=True)
                raise HTTPException(404, SENZA_PROGETTO)
        except ClientDisconnect:
            if carico is not None:             # il pezzo interrotto si rifà intero, quelli prima restano
                a_meta = True
                with open(temporaneo, "ab") as f:
                    f.truncate(da)
            raise
        finally:
            if not a_meta:
                temporaneo.unlink(missing_ok=True)
        log.info("job %s: in coda", job_id)
        return job

    @app.get("/api/job")
    def elenco(utente: dict = Depends(utente_corrente)):
        return repo.elenco_job(pool, utente)

    @app.get("/api/job/{job_id}")
    def dettaglio(job_id: str, utente: dict = Depends(utente_corrente)):
        sul_drive = next((t for t in disco.testi(utente) if str(t["id"]) == job_id), {}) if disco.di(utente) else {}
        job = repo.job_visibile(pool, utente, job_id)
        if job is None:
            raise HTTPException(404, NON_TROVATO)
        return {**job, **sul_drive}

    @app.post("/api/job/{job_id}/annulla")
    def annulla(job_id: str, utente: dict = Depends(utente_corrente)):
        job = repo.annulla_job(pool, utente, job_id)
        if job is None:
            raise HTTPException(404, NON_TROVATO)
        # se era in coda l'audio si cancella qui; se era in elaborazione ci pensa anche il worker
        elimina_audio(cfg, job["id"])
        log.info("job %s: annullato", job["id"])
        return {"ok": True}

    @app.delete("/api/job/{job_id}")
    def elimina(job_id: str, utente: dict = Depends(utente_corrente)):
        if disco.di(utente) and disco.elimina(utente, [job_id]):
            return {"ok": True}
        job = repo.elimina_job(pool, utente, job_id)
        if job is None:
            raise HTTPException(404, NON_TROVATO)
        elimina_audio(cfg, job["id"])          # testo e segmenti spariscono con la riga del database
        log.info("job %s: eliminato", job["id"])
        return {"ok": True}

    @app.put("/api/job/{job_id}/titolo")
    def rinomina(job_id: str, dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        titolo = formati.titolo_pulito(str(dati.get("titolo", "")))
        job = (disco.rinomina(utente, job_id, titolo) if disco.di(utente) else None
               ) or repo.rinomina_job(pool, utente, job_id, titolo)
        if job is None:
            raise HTTPException(404, NON_TROVATO)
        return job

    def testo_di(utente: dict, job_id: str) -> dict | None:
        """Un testo finito, da dove sta. Quelli appena trascritti sono nel database finché il worker non li porta."""
        job = repo.job_con_testo(pool, utente, job_id)
        if job is None and disco.di(utente):
            job = next(iter(disco.con_testo(utente, [job_id])), None)
        return job

    @app.get("/api/job/{job_id}/righe")
    def righe(job_id: str, da: int = 0, utente: dict = Depends(utente_corrente)):
        """
        Il testo per la pagina di lettura: le righe con i tempi.
        Mentre il worker lavora sono le righe salvate finora: la pagina chiede solo quelle che non ha ancora
        (`da` = quante ne ha già).
        """
        job = testo_di(utente, job_id)
        if job is not None:
            return {"stato": "completato", **contenuto(job)}
        job = repo.job_in_diretta(pool, utente, job_id)
        if job is None:
            raise HTTPException(404, NON_TROVATO)
        return {"stato": job["stato"], "avanzamento_s": job["avanzamento_s"],
                "righe": formati.righe(job["segmenti"])[max(da, 0):]}

    def contenuto(job: dict) -> dict:
        segmenti = formati.segmenti_di(job)
        return {"versione": formati.versione(job["testo"], segmenti),
                "righe": formati.righe(segmenti, job["segmenti"] is not None or not formati.senza_tempi(job["testo"]))}

    async def correzione(request: Request, _utente: dict = Depends(utente_corrente)) -> dict:
        """Il JSON di una correzione. Dichiarato come Body(...) verrebbe letto prima di controllare l'accesso."""
        try:
            dati = json.loads(await leggi_corpo(request, CORREZIONE_MAX, "Il testo è troppo lungo."))
        except (ValueError, RecursionError):
            dati = None
        if not isinstance(dati, dict):
            raise HTTPException(400, "Testo non valido.")
        return dati

    @app.put("/api/job/{job_id}/testo")
    def correggi(job_id: str, dati: dict = Depends(correzione), utente: dict = Depends(utente_corrente)):
        """
        Una trascrizione si corregge riga per riga: una per segmento, nello stesso ordine, così i tempi restano;
        le righe vuote spariscono. La pagina rimanda la versione da cui è partita: se nel
        frattempo il testo è cambiato, per esempio da un altro dispositivo, non si sovrascrive niente.
        """
        job = testo_di(utente, job_id)
        if job is None:
            raise HTTPException(404, NON_TROVATO)
        segmenti = formati.segmenti_di(job)
        if dati.get("versione") != formati.versione(job["testo"], segmenti):
            raise HTTPException(409, CORRETTO_ALTROVE)
        nuove = dati.get("righe")
        if not isinstance(nuove, list) or len(nuove) != len(segmenti) or not all(isinstance(r, str) for r in nuove):
            raise HTTPException(400, "Testo non valido.")
        pulite = map(formati.riga_pulita, nuove)
        segmenti = [(a, b, t) for (a, b, _), t in zip(segmenti, pulite, strict=True) if t]
        sul_file = "drive_id" in job
        testo = formati.riscritto(job["testo"], segmenti) if sul_file else pipeline.formatta(segmenti)
        if not segmenti:
            raise HTTPException(400, "Il testo non può essere vuoto: per rimuoverlo utilizzare «Elimina».")
        if len(testo.encode()) > formati.TESTO_MAX:
            raise HTTPException(413, "Il testo è troppo lungo.")
        if sul_file:
            if not disco.salva(utente, job, testo):
                raise HTTPException(409, CORRETTO_ALTROVE)
        elif not repo.salva_testo(pool, utente, job["id"], testo, segmenti):
            raise HTTPException(404, NON_TROVATO)
        log.info("job %s: testo corretto", job["id"])
        return contenuto({**job, "testo": testo, "segmenti": None if sul_file else segmenti})

    @app.get("/api/job/{job_id}/testo")
    def scarica(job_id: str, formato: str = "txt", tempi: bool = True, utente: dict = Depends(utente_corrente)):
        job = testo_di(utente, job_id)
        if job is None:
            raise HTTPException(404, NON_TROVATO)
        if formato not in formati.TIPI:
            raise HTTPException(400, "Formato non valido.")
        file = formati.esporta(job, formato, tempi)
        riserva = f"trascrizione_{dt.date.today():%Y%m%d}_{str(job['id'])[:8]}"
        return Response(file, media_type=formati.TIPI[formato],
                        headers={"Content-Disposition": formati.allegato(job["titolo"], formato, riserva)})

    # --- riassunti e chat con Claude: per l'utente del drive e gli account «lavoro» ---

    def con_agente(utente: dict) -> bool:
        return cfg.agente and (disco.di(utente) or utente["lavoro"])

    def utente_con_agente(utente: dict = Depends(utente_corrente)) -> dict:
        if not con_agente(utente):
            raise HTTPException(404, NON_TROVATO)
        return utente

    @app.get("/api/job/{job_id}/riassunto")
    def riassunto(job_id: str, scarica: str = "", utente: dict = Depends(utente_con_agente)):
        r = (disco if disco.di(utente) else archivio).con_riassunto(utente, job_id)
        if r is None or (scarica and not r["riassunto"]):
            raise HTTPException(404, NON_TROVATO)
        if not scarica:
            return {"stato": r["lavorazione"], "versione": r["riassunto_id"], "testo": r["testo_riassunto"]}
        if scarica not in ("md", "pdf"):
            raise HTTPException(400, "Formato non valido.")
        testo = r["testo_riassunto"]
        return Response(pdf.da_markdown(r["titolo"], testo) if scarica == "pdf" else testo.encode(),
                        media_type=formati.TIPI[scarica], headers={
            "Content-Disposition": formati.allegato(f"{r['titolo']} (lavorato)", scarica, "riassunto")})

    @app.get("/api/job/{job_id}/claude")
    def leggi_chat(job_id: str, utente: dict = Depends(utente_con_agente)):
        chat = repo.chat_di(pool, utente, job_id)
        if chat is None:
            raise HTTPException(404, NON_TROVATO)
        return chat

    @app.post("/api/job/{job_id}/claude")
    def scrivi_chat(job_id: str, dati: dict = Body(...), utente: dict = Depends(utente_con_agente)):
        """Con «testo» si risponde a Claude; senza, comincia lui, o riprova dopo un errore."""
        testo = str(dati.get("testo") or "").strip()
        if len(testo) > MESSAGGIO_MAX:
            raise HTTPException(400, f"Al massimo {MESSAGGIO_MAX} caratteri.")
        esito = repo.chat_scrivi(pool, utente, job_id, testo)
        if esito is None:
            raise HTTPException(404, NON_TROVATO)
        if not esito:
            raise HTTPException(409, "Risposta di Claude in corso di elaborazione.")
        return leggi_chat(job_id, utente)

    # --- raccolta: i testi finiti -------------------------------------------

    def scelti(dati: dict) -> list:
        """Gli ID di una selezione. Quelli che non sono dell'utente li scarta repo, senza dirlo."""
        ids = dati.get("ids")
        if not isinstance(ids, list) or not 1 <= len(ids) <= SELEZIONE_MAX:
            raise HTTPException(400, f"Selezionare da 1 a {SELEZIONE_MAX} testi.")
        return ids

    def almeno_uno(righe: list[dict]) -> list[dict]:
        if not righe:
            raise HTTPException(404, NON_TROVATO)
        return righe

    @app.get("/api/testi")
    def raccolta(utente: dict = Depends(utente_corrente)):
        nel_database = repo.testi_di(pool, utente)       # prima questi: uno può passare al drive proprio adesso
        sul_drive = disco.testi(utente) if disco.di(utente) else []
        gia = {t["id"] for t in sul_drive}
        return sul_drive + [t for t in nel_database if t["id"] not in gia]

    @app.post("/api/testi/cerca")
    def cerca(dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        """Le parole cercate stanno nel corpo e non nell'indirizzo, come il titolo."""
        parole = formati.riga_pulita(str(dati.get("parole", ""))[:200])
        if len(parole) < 2:
            raise HTTPException(400, "Inserire almeno due caratteri.")
        return (disco.cerca(utente, parole) if disco.di(utente) else []) + repo.cerca_testi(pool, utente, parole)

    @app.post("/api/testi/sposta")
    def sposta(dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        progetto = dati.get("progetto")
        if progetto is not None and type(progetto) is not int:
            raise HTTPException(400, "Progetto non valido.")
        ids = scelti(dati)
        spostati = disco.sposta(utente, ids, progetto) if disco.di(utente) else []
        return almeno_uno(spostati + repo.sposta_testi(pool, utente, ids, progetto))

    @app.post("/api/testi/conserva")
    def conserva(dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        """Senza scadenza oppure, con «sempre» falso, per altri giorni contati da adesso."""
        if utente["lavoro"]:
            raise HTTPException(403, "Con questo account i testi vengono eliminati dopo 24 ore: "
                                     "è necessario scaricarli.")
        giorni = None if dati.get("sempre", True) else cfg.giorni_conservazione
        righe = almeno_uno(repo.conserva_testi(pool, utente, scelti(dati), giorni))
        log.info("testi %s: %s", "conservati" if giorni is None else "con una nuova scadenza", len(righe))
        return righe

    @app.post("/api/testi/elimina")
    def elimina_testi(dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        ids = scelti(dati)
        eliminati = disco.elimina(utente, ids) if disco.di(utente) else []
        righe = almeno_uno(eliminati + repo.elimina_testi(pool, utente, ids))
        log.info("testi eliminati: %s", len(righe))
        return righe

    @app.post("/api/testi/scarica")
    def scarica_testi(dati: dict = Body(...), utente: dict = Depends(utente_corrente)):
        """Uno .zip di .txt. I testi si leggono uno alla volta mentre il file parte."""
        ids = scelti(dati)
        dal_drive = disco.con_testo(utente, ids) if disco.di(utente) else []
        righe = almeno_uno(dal_drive + repo.titoli_di(pool, utente, ids))
        nomi, tempi = formati.nomi_diversi([r["titolo"] for r in righe]), bool(dati.get("tempi", True))

        def letti():
            for riga, nome in zip(righe, nomi, strict=True):
                job = riga if "testo" in riga else repo.job_con_testo(pool, utente, riga["id"])
                if job:                                                        # può essere appena stato eliminato
                    yield nome, riga["creato_il"], formati.esporta(job, "txt", tempi)

        return StreamingResponse(formati.zip_di(letti()), media_type="application/zip", headers={
            "Content-Disposition": formati.allegato(f"testi {dt.date.today()}", "zip", "testi")})

    # --- amministrazione --------------------------------------------------

    def admin_corrente(utente: dict = Depends(utente_corrente)) -> dict:
        if utente["ruolo"] != "admin":
            raise HTTPException(403, "Riservato all'amministratore.")
        return utente

    def limite_opzionale(dati: dict, campo: str) -> int | None:
        valore = dati.get(campo)
        if valore in (None, ""):
            return None
        try:
            numero = int(valore)
        except (TypeError, ValueError):
            raise HTTPException(400, f"{campo} deve essere un numero.") from None
        if not 1 <= numero <= 100_000:
            raise HTTPException(400, f"{campo} fuori dai limiti.")
        return numero

    @app.get("/api/admin/utenti")
    def admin_utenti(_admin: dict = Depends(admin_corrente)):
        return repo.elenco_utenti(pool)

    @app.put("/api/admin/utenti/{utente_id}")
    def admin_aggiorna_utente(utente_id: int, dati: dict = Body(...), admin: dict = Depends(admin_corrente)):
        riga = repo.aggiorna_utente(pool, admin, utente_id, bool(dati.get("attivo", True)),
                                    limite_opzionale(dati, "max_mb"), limite_opzionale(dati, "max_minuti"),
                                    limite_opzionale(dati, "max_job_giorno"))
        if riga is None:
            raise HTTPException(400 if utente_id == admin["id"] else 404,
                                "Non è possibile disattivare il proprio account."
                                if utente_id == admin["id"] else NON_TROVATO)
        log.info("utente %s aggiornato dall'admin", utente_id)
        return {"ok": True}

    @app.delete("/api/admin/utenti/{utente_id}")
    def admin_elimina_utente(utente_id: int, admin: dict = Depends(admin_corrente)):
        """Per sempre, con tutto quello che ha. Se sta trascrivendo il worker si ferma da solo."""
        job = repo.elimina_utente(pool, admin, utente_id)
        if job is None:
            raise HTTPException(400 if utente_id == admin["id"] else 404,
                                "Non è possibile eliminare il proprio account."
                                if utente_id == admin["id"] else NON_TROVATO)
        for j in job:
            elimina_audio(cfg, j)
        for avanzo in cfg.cartella_audio.glob(f"u{utente_id}-*"):
            avanzo.unlink(missing_ok=True)
        log.info("utente %s eliminato dall'admin", utente_id)
        return {"ok": True}

    @app.get("/api/admin/inviti")
    def admin_inviti(_admin: dict = Depends(admin_corrente)):
        return repo.inviti_in_attesa(pool)

    @app.post("/api/admin/inviti", status_code=201)
    def admin_crea_invito(dati: dict = Body(...), admin: dict = Depends(admin_corrente)):
        email = str(dati.get("email", "")).strip()[:320]
        if "@" not in email:
            raise HTTPException(400, "Email non valida.")
        if repo.utente_per_email(pool, email):
            raise HTTPException(409, "Esiste già un utente con questa email.")
        token = sicurezza.nuovo_token()
        invito = repo.crea_invito(pool, admin, sicurezza.impronta(token), email, "user", cfg.giorni_invito,
                                  dati.get("lavoro") is True)
        # gli inviti creano solo utenti normali: un altro amministratore si fa dal server (crea-admin).
        # il link lo compone la pagina (dopo il #, così il token non finisce nei log del server)
        return {**invito, "token": token}

    @app.delete("/api/admin/inviti/{prefisso}")
    def admin_revoca_invito(prefisso: str, _admin: dict = Depends(admin_corrente)):
        if not repo.revoca_invito(pool, prefisso):
            raise HTTPException(404, NON_TROVATO)
        return {"ok": True}

    @app.get("/api/admin/coda")
    def admin_coda(_admin: dict = Depends(admin_corrente)):
        return repo.coda_admin(pool)

    @app.put("/api/admin/job/{job_id}/priorita")
    def admin_priorita(job_id: str, dati: dict = Body(...), _admin: dict = Depends(admin_corrente)):
        try:
            priorita = int(dati.get("priorita"))
        except (TypeError, ValueError):
            raise HTTPException(400, "Priorità non valida.") from None
        if not -100 <= priorita <= 100:
            raise HTTPException(400, "La priorità va da -100 a 100.")
        if repo.imposta_priorita(pool, job_id, priorita) is None:
            raise HTTPException(404, "Job non trovato o non più in coda.")
        return {"ok": True}

    # --- varie --------------------------------------------------------------

    @app.get("/salute", include_in_schema=False)
    def salute():
        with pool.connection() as c:
            c.execute("SELECT 1")
        return {"ok": True}

    @app.middleware("http")
    async def intestazioni(request: Request, call_next):
        risposta = await call_next(request)
        h = risposta.headers
        percorso = request.url.path
        if percorso.startswith("/api/"):
            h["Cache-Control"] = "no-store"
        elif percorso.startswith("/font/") and risposta.status_code in (200, 304):
            h["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            # prima di usare la copia che ha, il browser chiede se il file è cambiato (ETag, di solito risponde 304):
            # dopo un deploy arrivano subito i file nuovi. Senza «private» Cloudflare lo riscrive in «tienili 4 ore»,
            # e nel browser si mescolerebbero moduli vecchi e nuovi
            h["Cache-Control"] = "private, no-cache"
        h["Content-Security-Policy"] = CSP
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"
        h["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=(), payment=(), usb=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        if cfg.cookie_sicuro:
            h["Strict-Transport-Security"] = "max-age=31536000"
        return risposta

    @app.exception_handler(HTTPException)
    async def errore_http(_request: Request, exc: HTTPException):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(repo.Limite)
    async def oltre_il_limite(_request: Request, exc: repo.Limite):
        return JSONResponse({"detail": str(exc)}, status_code=429)

    @app.exception_handler(drive.ErroreDrive)
    async def drive_assente(_request: Request, exc: drive.ErroreDrive):
        log.warning("drive: %s", exc)
        return JSONResponse({"detail": "Drive non raggiungibile: riprovare tra qualche minuto."}, status_code=503)

    @app.exception_handler(DataError)
    @app.exception_handler(UnicodeEncodeError)
    async def caratteri_vietati(_request: Request, _exc: Exception):
        """Caratteri che il database non accetta, per esempio il byte zero: l'errore è di chi li manda."""
        return JSONResponse({"detail": "Sono presenti caratteri non validi."}, status_code=400)

    @app.exception_handler(ClientDisconnect)
    async def invio_interrotto(_request: Request, _exc: ClientDisconnect):
        """Chi carica ha annullato, o è caduta la linea: non è un errore da scrivere nei log."""
        return Response(status_code=400)

    @app.post("/condividi")
    def condividi():
        """«Condividi» lo gestisce sw.js nel telefono. Se non c'è ancora, si apre solo la pagina."""
        return RedirectResponse("/", 303)

    app.mount("/", StaticFiles(directory=CARTELLA_WEB, html=True), name="web")
    return app
