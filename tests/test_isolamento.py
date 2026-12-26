"""Un utente non può mai leggere, scaricare, modificare o cancellare dati di un altro."""

import io
import uuid
import zipfile

import pytest

from trascrivo import repo

# quello che legge o cambia il contenuto di una trascrizione: solo il proprietario
CONTENUTO = (("get", "/righe", None), ("get", "/testo?formato=txt&tempi=0", None), ("get", "/testo?formato=srt", None),
             ("get", "/testo?formato=vtt", None), ("get", "/testo?formato=docx", None),
             ("put", "/testo", {"righe": ["rubato"] * 6}), ("put", "/titolo", {"titolo": "rubato"}))
# le operazioni della raccolta su una selezione di testi
SELEZIONE = (("sposta", {"progetto": None}), ("conserva", {"sempre": True}), ("conserva", {"sempre": False}),
             ("scarica", {"tempi": False}), ("elimina", {}))


def chiama(cliente, metodo, url, corpo):
    return getattr(cliente, metodo)(url, **({} if corpo is None else {"json": corpo}))


def test_bruno_non_vede_i_job_di_anna(utenti, job_completato_di_anna):
    job = job_completato_di_anna
    bruno = utenti["bruno"]
    assert bruno.get("/api/job").json() == [] and bruno.get("/api/testi").json() == []
    assert bruno.get(f"/api/job/{job}").status_code == 404
    assert bruno.get(f"/api/job/{job}/testo").status_code == 404
    assert bruno.delete(f"/api/job/{job}").status_code == 404
    assert bruno.post(f"/api/job/{job}/annulla").status_code == 404
    # e il job di anna è ancora lì, intatto
    assert utenti["anna"].get(f"/api/job/{job}/testo").status_code == 200


@pytest.mark.parametrize("id_indovinato", [str(uuid.uuid4()), "1", "../../etc/passwd", "%00", "' OR 1=1 --"])
def test_id_indovinati_o_malformati(utenti, id_indovinato):
    for metodo, percorso in (("get", ""), ("get", "/testo"), ("delete", ""), ("post", "/annulla")):
        r = getattr(utenti["bruno"], metodo)(f"/api/job/{id_indovinato}{percorso}")
        # 405: il percorso con ../ esce da /api/job e arriva ai file statici, che accettano solo GET
        assert r.status_code in (404, 405), (metodo, percorso, r.status_code)
        assert "frase" not in r.text


@pytest.mark.parametrize("chi", ["bruno", "admin"])
def test_contenuto_solo_al_proprietario(utenti, job_completato_di_anna, chi):
    prima = utenti["anna"].get(f"/api/job/{job_completato_di_anna}").json()
    # le correzioni vogliono la versione del testo: gli altri sono respinti anche se la conoscono
    versione = utenti["anna"].get(f"/api/job/{job_completato_di_anna}/righe").json()["versione"]
    contenuto = [(m, p, corpo and {**corpo, "versione": versione}) for m, p, corpo in CONTENUTO]
    for metodo, percorso, corpo in contenuto:
        r = chiama(utenti[chi], metodo, f"/api/job/{job_completato_di_anna}{percorso}", corpo)
        assert r.status_code == 404, (metodo, percorso)
    assert utenti[chi].post("/api/testi/cerca", json={"parole": "frase segreta"}).json() == []
    assert utenti[chi].post("/api/testi/cerca", json={"parole": "lezione"}).json() == []
    # niente è cambiato, e per anna funziona tutto
    assert utenti["anna"].get(f"/api/job/{job_completato_di_anna}").json() == prima
    assert "frase segreta numero 0" in utenti["anna"].get(f"/api/job/{job_completato_di_anna}/testo").text
    for metodo, percorso, corpo in contenuto:
        r = chiama(utenti["anna"], metodo, f"/api/job/{job_completato_di_anna}{percorso}", corpo)
        assert r.status_code == 200, (metodo, percorso)


def test_testo_in_diretta_solo_al_proprietario(utenti, pool):
    job = utenti["anna"].carica().json()["id"]
    preso = repo.prendi_prossimo(pool)
    repo.salva_checkpoint(pool, preso["id"], [(0.0, 9.0, "frase in corso")], 9.0)
    assert utenti["anna"].get(f"/api/job/{job}/righe").json()["righe"][0]["testo"] == "frase in corso"
    for chi in ("bruno", "admin"):
        assert utenti[chi].get(f"/api/job/{job}/righe").status_code == 404


@pytest.mark.parametrize("id_indovinato", [str(uuid.uuid4()), "1", "%00", "' OR 1=1 --"])
def test_contenuto_con_id_indovinati(utenti, id_indovinato):
    for metodo, percorso, corpo in CONTENUTO:
        r = chiama(utenti["anna"], metodo, f"/api/job/{id_indovinato}{percorso}", corpo)
        assert r.status_code == 404, (metodo, percorso)


def test_admin_vede_metadati_ma_non_il_testo(utenti, job_completato_di_anna):
    job = job_completato_di_anna
    metadati = utenti["admin"].get(f"/api/job/{job}").json()
    assert metadati["stato"] == "completato" and metadati["titolo"] is None      # il titolo dice già di cosa si parla
    nella_coda = utenti["admin"].get("/api/admin/coda").json()[0]
    assert "titolo" not in nella_coda and "progetto" not in nella_coda | metadati       # né il nome del progetto
    assert utenti["admin"].get(f"/api/job/{job}/testo").status_code == 404
    assert utenti["admin"].delete(f"/api/job/{job}").status_code == 404


def stato_di(cliente):
    return {t["id"]: t for t in cliente.get("/api/testi").json()}


@pytest.mark.parametrize("chi", ["bruno", "admin"])
@pytest.mark.parametrize(("operazione", "corpo"), SELEZIONE)
def test_selezione_mista_tocca_solo_i_propri(utenti, job_completato_di_anna, testo_pronto, chi, operazione, corpo):
    """Tra gli ID scelti ce n'è uno di anna: chi non è anna non lo legge e non lo cambia, i suoi sì."""
    anna, altro = utenti["anna"], utenti[chi]
    prima = stato_di(anna)
    di_anna = [job_completato_di_anna, job_completato_di_anna.upper(), f"{{{job_completato_di_anna}}}"]
    r = altro.post(f"/api/testi/{operazione}", json={"ids": di_anna, **corpo})
    assert r.status_code == 404 and "frase" not in r.text
    suo = testo_pronto(altro, "testo mio", titolo="Mio")
    r = altro.post(f"/api/testi/{operazione}", json={"ids": [*di_anna, suo, "1", None, "' OR 1=1 --"], **corpo})
    assert r.status_code == 200
    if operazione == "scarica":
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            assert {n: z.read(n).strip() for n in z.namelist()} == {"Mio.txt": b"testo mio"}
    else:
        assert [x["id"] for x in r.json()] == [suo]
    assert stato_di(anna) == prima


def test_progetto_di_un_altro(utenti, job_completato_di_anna, testo_pronto):
    """Non si mettono testi, propri o altrui, nel progetto di un altro."""
    anna, bruno = utenti["anna"], utenti["bruno"]
    di_anna = anna.post("/api/progetti", json={"nome": "Di Anna"}).json()["id"]
    di_bruno = bruno.post("/api/progetti", json={"nome": "Di Bruno"}).json()["id"]
    suo = testo_pronto(bruno)
    assert bruno.post("/api/testi/sposta", json={"ids": [suo], "progetto": di_anna}).status_code == 404
    assert bruno.post("/api/testi/sposta", json={"ids": [job_completato_di_anna], "progetto": di_bruno}
                      ).status_code == 404
    assert [t["progetto_id"] for t in bruno.get("/api/testi").json()] == [None]
    assert [t["progetto_id"] for t in anna.get("/api/testi").json()] == [None]


def test_progetti_isolati(utenti):
    p = utenti["anna"].post("/api/progetti", json={"nome": "Analisi 1", "glossario": "derivata"}).json()
    bruno = utenti["bruno"]
    assert bruno.get("/api/progetti").json() == []
    assert bruno.put(f"/api/progetti/{p['id']}", json={"nome": "rubato"}).status_code == 404
    assert bruno.delete(f"/api/progetti/{p['id']}").status_code == 404
    # bruno non può nemmeno usare il progetto di anna (e quindi il suo glossario)
    assert bruno.carica(progetto=p["id"]).status_code == 404
    assert utenti["anna"].get("/api/progetti").json()[0]["nome"] == "Analisi 1"


def test_senza_accesso(app, utenti):
    from fastapi.testclient import TestClient
    anonimo = TestClient(app)
    assert anonimo.get("/api/job").status_code == 401
    assert anonimo.post("/api/job", content=b"x").status_code == 401
    assert anonimo.get("/api/testi").status_code == 401
    assert anonimo.post("/api/avvisi", json={"endpoint": "x"}).status_code == 401
    assert anonimo.get("/api/avvisi/ultimo").status_code == 401
    assert anonimo.post("/api/testi/cerca", json={"parole": "frase"}).status_code == 401
    for metodo, percorso, corpo in CONTENUTO:
        assert chiama(anonimo, metodo, f"/api/job/{uuid.uuid4()}{percorso}", corpo).status_code == 401
    for operazione, corpo in SELEZIONE:
        r = anonimo.post(f"/api/testi/{operazione}", json={"ids": [str(uuid.uuid4())], **corpo})
        assert r.status_code == 401, operazione


def test_csrf_obbligatorio(utenti):
    anna = utenti["anna"]
    job = anna.carica().json()["id"]
    r = anna.http.post(f"/api/job/{job}/annulla")                    # senza intestazione X-CSRF
    assert r.status_code == 403
    r = anna.http.post(f"/api/job/{job}/annulla", headers={"X-CSRF": "sbagliato"})
    assert r.status_code == 403


def test_csrf_sul_contenuto(utenti, job_completato_di_anna):
    anna = utenti["anna"]
    assert anna.http.post("/api/testi/cerca", json={"parole": "frase"}).status_code == 403      # senza X-CSRF
    assert anna.http.post("/api/avvisi", json={"endpoint": "x"}).status_code == 403
    for metodo, percorso, corpo in CONTENUTO:
        if metodo != "get":
            r = chiama(anna.http, metodo, f"/api/job/{job_completato_di_anna}{percorso}", corpo)
            assert r.status_code == 403, (metodo, percorso)
    for operazione, corpo in SELEZIONE:
        r = anna.http.post(f"/api/testi/{operazione}", json={"ids": [job_completato_di_anna], **corpo})
        assert r.status_code == 403, operazione
    prima, dopo = anna.get("/api/testi").json(), anna.get(f"/api/job/{job_completato_di_anna}").json()
    assert len(prima) == 1 and prima[0]["testo_scade_il"] and dopo["titolo"].startswith("Lezione 3")


def test_login_da_altro_sito_rifiutato(app, utenti):
    from fastapi.testclient import TestClient
    r = TestClient(app).post("/api/accesso", json={"email": "anna@esempio.it", "password": "x"},
                             headers={"Origin": "https://malevolo.example"})
    assert r.status_code == 403


def test_password_sbagliata(app, utenti):
    from fastapi.testclient import TestClient
    r = TestClient(app).post("/api/accesso", json={"email": "anna@esempio.it", "password": "sbagliata"})
    assert r.status_code == 401
