"""Coda con priorità, annullamento, riavvio con job a metà, cancellazione dell'audio."""

import asyncio
import logging
import uuid
import wave

import pytest

from trascrivo import audio, repo
from trascrivo.worker import file_job


def test_job_admin_supera_quelli_degli_utenti(utenti, pool):
    a1 = utenti["anna"].carica().json()["id"]
    b1 = utenti["bruno"].carica().json()["id"]
    adm = utenti["admin"].carica().json()["id"]
    a2 = utenti["anna"].carica().json()["id"]

    ordine = []
    while (job := repo.prendi_prossimo(pool)) is not None:
        ordine.append(str(job["id"]))
    assert ordine == [adm, a1, b1, a2]


def test_posizione_in_coda(utenti):
    utenti["anna"].carica()
    utenti["admin"].carica()
    mio = utenti["bruno"].get("/api/job").json()
    assert len(mio) == 0
    utenti["bruno"].carica()
    mio = utenti["bruno"].get("/api/job").json()
    assert mio[0]["davanti"] == 2


def test_admin_annulla_job_di_un_utente(utenti, cfg):
    job = utenti["anna"].carica().json()["id"]
    assert file_job(cfg, job)["originale"].exists()
    r = utenti["admin"].post(f"/api/job/{job}/annulla")
    assert r.status_code == 200
    assert utenti["anna"].get(f"/api/job/{job}").json()["stato"] == "annullato"
    assert not file_job(cfg, job)["originale"].exists()      # audio di un job annullato cancellato subito


def test_utente_non_annulla_job_altrui(utenti):
    job = utenti["anna"].carica().json()["id"]
    assert utenti["bruno"].post(f"/api/job/{job}/annulla").status_code == 404
    assert utenti["anna"].get(f"/api/job/{job}").json()["stato"] == "in_coda"


def test_worker_completa_e_cancella_audio(utenti, worker, cfg):
    job = utenti["anna"].carica().json()["id"]
    worker.avvio()
    assert worker.esegui_uno()
    dati = utenti["anna"].get(f"/api/job/{job}").json()
    assert dati["stato"] == "completato" and dati["testo_scade_il"]
    f = file_job(cfg, job)
    assert not f["originale"].exists() and not f["wav"].exists()
    assert list(cfg.cartella_dati.rglob("*.*")) == []         # su disco non resta niente: il testo è nel DB
    testo = utenti["anna"].get(f"/api/job/{job}/testo")
    assert testo.status_code == 200 and "frase segreta numero 5" in testo.text
    assert "attachment" in testo.headers["content-disposition"]


@pytest.mark.parametrize("rotto", [False, True])
def test_wav_vero_cancellato_dopo_la_lettura(utenti, worker, cfg, monkeypatch, rotto):
    """Il WAV è mappato in memoria mentre si trascrive: a job concluso (bene o male) deve comunque sparire."""
    def converti(_sorgente, destinazione, _normalizza):
        with wave.open(str(destinazione), "wb") as f:
            f.setparams((1, 2, audio.FREQUENZA, 0, "NONE", ""))
            f.writeframes(bytes(2 * 30 * audio.FREQUENZA))         # 30 s
    monkeypatch.setattr(worker, "_converti", converti)
    monkeypatch.setattr(worker, "_leggi", audio.leggi_wav)
    if rotto:
        def segmenti(dati, *_):
            yield 0.0, 9.0, f"letto {len(dati)}"
            raise RuntimeError
        monkeypatch.setattr(worker.motore, "segmenti", segmenti)
    job = utenti["anna"].carica().json()["id"]
    assert worker.esegui_uno()
    dati = utenti["anna"].get(f"/api/job/{job}").json()
    assert dati["stato"] == ("errore" if rotto else "completato") and dati["durata_s"] == 30
    assert not file_job(cfg, job)["wav"].exists()


def test_riavvio_con_job_in_elaborazione_riprende_dal_checkpoint(utenti, worker, pool, cfg):
    job = utenti["anna"].carica().json()["id"]
    preso = repo.prendi_prossimo(pool)             # il worker lo prende...
    f = file_job(cfg, job)
    f["wav"].write_bytes(b"wav")                   # ...lo converte...
    # ...e muore dopo aver confermato 25 s; un segmento oltre il checkpoint è scritto ma non confermato
    # ...e muore dopo aver confermato 25 s di lavoro (segmenti e punto salvati insieme nel database)
    assert repo.salva_checkpoint(pool, preso["id"], [(0.0, 9.0, "prima"), (10.0, 19.0, "seconda")], 25.0)

    worker.avvio()                                 # riavvio: torna in coda
    assert utenti["anna"].get(f"/api/job/{job}").json()["stato"] == "in_coda"
    assert worker.esegui_uno()

    assert worker.motore.ripartenze == [int(35 * 16000)]   # ripartito da 25 s, non da zero
    testo = utenti["anna"].get(f"/api/job/{job}/testo").text
    assert "prima" in testo and "seconda" in testo and "numero 0 lunghezza" in testo
    with pool.connection() as c:                   # i segmenti di lavoro spariscono a job concluso
        assert c.execute("SELECT count(*) AS n FROM job_segmenti").fetchone()["n"] == 0


def test_annullato_durante_elaborazione(utenti, worker, pool, cfg, monkeypatch):
    job = utenti["anna"].carica().json()["id"]
    monkeypatch.setattr("trascrivo.pipeline.CHECKPOINT_OGNI_S", 0)
    originale = worker.motore.segmenti

    def segmenti_con_annullo(*a):
        for i, s in enumerate(originale(*a)):
            if i == 1:
                utenti["admin"].post(f"/api/job/{job}/annulla")
            yield s
    monkeypatch.setattr(worker.motore, "segmenti", segmenti_con_annullo)
    worker.esegui_uno()
    assert utenti["anna"].get(f"/api/job/{job}").json()["stato"] == "annullato"
    f = file_job(cfg, job)
    assert not f["wav"].exists()
    with pool.connection() as c:
        riga = c.execute("SELECT testo, (SELECT count(*) FROM job_segmenti) AS n FROM job").fetchone()
    assert riga["testo"] is None and riga["n"] == 0


def test_log_senza_testo_trascritto(utenti, worker, caplog):
    caplog.set_level(logging.DEBUG)
    utenti["anna"].carica()
    worker.avvio()
    worker.esegui_uno()
    assert "job" in caplog.text
    assert "frase segreta" not in caplog.text


def test_audio_non_valido_rifiutato(utenti):
    r = utenti["anna"].carica(b"NOAUDIO...")
    assert r.status_code == 415
    assert utenti["anna"].get("/api/job").json() == []


def test_limite_dimensione(utenti):
    r = utenti["anna"].carica(b"x" * (6 * 2**20))
    assert r.status_code == 413


def test_limite_durata(utenti):
    """Una registrazione si ferma da sola a 60 minuti: qualche secondo in più non la fa rifiutare."""
    assert utenti["anna"].carica(b"dura 3625").status_code == 201
    assert utenti["anna"].carica(b"dura 3660").status_code == 413


def test_caricamento_annullato_a_meta(app, utenti, cfg):
    """Il browser chiude il collegamento mentre manda il file: non resta niente sul server e nessun errore nei log."""
    anna = utenti["anna"]
    cookie = "; ".join(f"{c.name}={c.value}" for c in anna.http.cookies.jar)
    scope = {"type": "http", "http_version": "1.1", "method": "POST", "scheme": "http", "path": "/api/job", "query_string": b"",
             "headers": [(b"cookie", cookie.encode()), (b"x-csrf", anna.csrf.encode())], "client": ("1.2.3.4", 5)}
    arrivi = iter([{"type": "http.request", "body": b"x" * 5000, "more_body": True}, {"type": "http.disconnect"}])
    risposte = []

    async def ricevi():
        return next(arrivi)

    async def manda(messaggio):
        risposte.append(messaggio)

    asyncio.run(app(scope, ricevi, manda))
    assert risposte[0]["status"] == 400
    assert [p for p in cfg.cartella_dati.rglob("*") if p.is_file()] == [] and anna.get("/api/job").json() == []


def test_testo_salvato_nel_database(utenti, worker, pool):
    job = utenti["anna"].carica().json()["id"]
    worker.avvio()
    worker.esegui_uno()
    with pool.connection() as c:
        riga = c.execute("SELECT testo FROM job WHERE id = %s", (job,)).fetchone()
    assert "frase segreta numero 5" in riga["testo"]
    assert utenti["anna"].get(f"/api/job/{job}/testo").text == riga["testo"]
    # eliminato il job, il testo non esiste più da nessuna parte
    assert utenti["anna"].delete(f"/api/job/{job}").status_code == 200
    with pool.connection() as c:
        assert c.execute("SELECT count(*) AS n FROM job").fetchone()["n"] == 0


def pezzo(c, carico, da, totale, contenuto, **altro):
    return c.carica(contenuto, carico=carico, da=da, totale=totale, **altro)


def test_file_grande_mandato_a_pezzi(utenti, cfg):
    anna, bruno, uno = utenti["anna"], utenti["bruno"], str(uuid.uuid4())
    r = pezzo(anna, uno, 0, 9, b"dura")
    assert r.status_code == 202 and r.json() == {"ricevuti": 4} and anna.get("/api/job").json() == []
    # un pezzo perso o mandato due volte: il server dice da dove riprendere e non rovina quello che ha
    for da in (0, 7):
        r = pezzo(anna, uno, da, 9, b"xxxx")
        assert r.status_code == 409 and r.json()["ricevuti"] == 4
    assert pezzo(bruno, uno, 4, 9, b"altro").json()["ricevuti"] == 0            # lo stesso codice, ma di un altro
    r = pezzo(anna, uno, 4, 9, b" 3000", titolo="Otto ore")
    assert r.status_code == 201 and r.json()["durata_s"] == 3000                # uniti: «dura 3000»
    assert [f.name for f in cfg.cartella_audio.iterdir()] == [f"{r.json()['id']}.in"]
    assert (cfg.cartella_audio / f"{r.json()['id']}.in").read_bytes() == b"dura 3000"


def test_pezzi_fuori_misura(utenti, cfg):
    anna, uno = utenti["anna"], str(uuid.uuid4())
    assert pezzo(anna, uno, 0, 6 * 2**20, b"x").status_code == 413               # si sa subito che non ci sta
    assert pezzo(anna, uno, 0, 3, b"xxxx").status_code == 400                   # più lungo di quanto dichiarato
    assert pezzo(anna, "../../etc/passwd", 0, 9, b"x").status_code == 422
    assert list(cfg.cartella_audio.iterdir()) == []
    for _ in range(10):
        assert pezzo(anna, str(uuid.uuid4()), 0, 9, b"x").status_code == 202
    assert pezzo(anna, str(uuid.uuid4()), 0, 9, b"x").status_code == 429


def test_pezzo_interrotto(app, utenti, cfg):
    """Cade la linea a metà del secondo pezzo: il primo resta, e si riprende da lì."""
    anna, uno = utenti["anna"], str(uuid.uuid4())
    pezzo(anna, uno, 0, 9, b"dura")
    cookie = "; ".join(f"{c.name}={c.value}" for c in anna.http.cookies.jar)
    scope = {"type": "http", "http_version": "1.1", "method": "POST", "scheme": "http", "path": "/api/job",
             "query_string": f"carico={uno}&da=4&totale=9".encode(),
             "headers": [(b"cookie", cookie.encode()), (b"x-csrf", anna.csrf.encode())], "client": ("1.2.3.4", 5)}
    arrivi = iter([{"type": "http.request", "body": b" 30", "more_body": True}, {"type": "http.disconnect"}])

    async def ricevi():
        return next(arrivi)

    async def manda(_messaggio):
        pass

    asyncio.run(app(scope, ricevi, manda))
    assert pezzo(anna, uno, 0, 9, b"dura").json()["ricevuti"] == 4
    assert pezzo(anna, uno, 4, 9, b" 3000").status_code == 201


def test_modello_fuori_dalla_memoria_quando_non_serve(pool, cfg, worker, monkeypatch):
    from trascrivo import worker as modulo
    monkeypatch.setattr(modulo, "RIPOSO_DOPO_S", 0)
    scaricato = []
    worker.motore.scarica = lambda: (scaricato.append(1), worker.fermati.set())
    worker.ciclo()
    assert scaricato
