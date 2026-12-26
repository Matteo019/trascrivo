"""La raccolta: progetti, conservazione, ricerca, operazioni su più testi."""

import datetime as dt
import io
import zipfile

import pytest

from trascrivo import app as modulo_app


def leggi(cliente, testo):
    return cliente.get(f"/api/job/{testo}/righe").json()


def raccolta(cliente):
    return cliente.get("/api/testi").json()


# --- leggere e scaricare --------------------------------------------------------------

def test_non_si_importano_file_di_testo(utenti):
    assert utenti["anna"].post("/api/testi", content=b"appunti").status_code == 405


def test_html_mai_interpretato(utenti, testo_pronto):
    anna, ostile = utenti["anna"], "<script>alert(1)</script><img src=x onerror=alert(1)>"
    testo = testo_pronto(anna, ostile, titolo=ostile)
    r = anna.get(f"/api/job/{testo}/testo")
    assert ostile in r.text and r.headers["content-type"].startswith("text/plain")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["content-disposition"].startswith("attachment")
    assert leggi(anna, testo)["righe"][0]["testo"] == ostile                # la pagina lo scrive con textContent


def test_docx_con_caratteri_speciali(utenti, testo_pronto):
    anna = utenti["anna"]
    r = anna.get(f"/api/job/{testo_pronto(anna, 'Uno & due <tre>', titolo='Appunti')}/testo", params={"formato": "docx"})
    documento = zipfile.ZipFile(io.BytesIO(r.content)).read("word/document.xml").decode()
    assert "Uno &amp; due &lt;tre&gt;" in documento and "Appunti.docx" in r.headers["content-disposition"]


def test_testo_vecchio_senza_segmenti(utenti, job_completato_di_anna, pool):
    """I job di prima della migrazione 004: i tempi si ritrovano dalle ore scritte nel testo."""
    anna = utenti["anna"]
    with pool.connection() as c:
        c.execute("UPDATE job SET segmenti = NULL, testo = testo || '[00:01:05] Un altro paragrafo.' WHERE id = %s",
                  (job_completato_di_anna,))
    righe = leggi(anna, job_completato_di_anna)["righe"]
    assert [r["inizio"] for r in righe] == [0, 65] and "frase segreta numero 5" in righe[0]["testo"]
    srt = anna.get(f"/api/job/{job_completato_di_anna}/testo", params={"formato": "srt"}).text
    assert srt.startswith("1\n00:00:00,000 --> ") and "\n00:01:05,000 --> 00:01:06,000\nUn altro paragrafo." in srt


# --- progetti ------------------------------------------------------------------------------

def test_progetto_con_un_nome_gia_usato(utenti):
    """«Crea e sposta» usa quella che c'è; un glossario scritto adesso invece non si perde in silenzio."""
    anna = utenti["anna"]
    prima = anna.post("/api/progetti", json={"nome": "Analisi", "glossario": "derivata"}).json()
    assert anna.post("/api/progetti", json={"nome": "Analisi"}).json() == prima
    assert anna.post("/api/progetti", json={"nome": "Analisi", "glossario": "integrale"}).status_code == 409
    assert anna.get("/api/progetti").json() == [prima]


def test_sposta_e_progetto_eliminato(utenti, job_completato_di_anna, testo_pronto):
    anna = utenti["anna"]
    progetto = anna.post("/api/progetti", json={"nome": "Analisi"}).json()["id"]
    altro = testo_pronto(anna)
    r = anna.post("/api/testi/sposta", json={"ids": [job_completato_di_anna, altro], "progetto": progetto})
    assert r.status_code == 200 and {t["progetto_id"] for t in raccolta(anna)} == {progetto}
    anna.post("/api/testi/sposta", json={"ids": [altro], "progetto": None})
    assert {t["id"]: t["progetto_id"] for t in raccolta(anna)} == {job_completato_di_anna: progetto, altro: None}
    # via il progetto, i testi restano
    assert anna.delete(f"/api/progetti/{progetto}").status_code == 200
    assert {t["id"]: t["progetto_id"] for t in raccolta(anna)} == {job_completato_di_anna: None, altro: None}
    for sbagliata in ("1", 1.5, True, [1], 10**30):
        r = anna.post("/api/testi/sposta", json={"ids": [altro], "progetto": sbagliata})
        assert r.status_code in (400, 404), sbagliata


# --- conservazione ------------------------------------------------------------------------------

def test_conservati_non_scadono(utenti, job_completato_di_anna, pool, worker, cfg, testo_pronto):
    anna = utenti["anna"]
    altro = testo_pronto(anna)
    r = anna.post("/api/testi/conserva", json={"ids": [job_completato_di_anna]})
    assert r.json() == [{"id": job_completato_di_anna, "testo_scade_il": None}]
    with pool.connection() as c:          # passano tre settimane
        c.execute("UPDATE job SET creato_il = creato_il - interval '21 days', finito_il = finito_il - interval "
                  "'21 days', testo_scade_il = testo_scade_il - interval '21 days'")
    worker.pulisci()
    assert [t["id"] for t in raccolta(anna)] == [job_completato_di_anna]
    assert anna.get(f"/api/job/{altro}/testo").status_code == 404
    # si può tornare indietro: i giorni si contano da adesso e i clic non si sommano
    for _ in range(3):
        r = anna.post("/api/testi/conserva", json={"ids": [job_completato_di_anna], "sempre": False})
    mancano = dt.datetime.fromisoformat(r.json()[0]["testo_scade_il"]) - dt.datetime.now(dt.UTC)
    giorni = dt.timedelta(days=cfg.giorni_conservazione)
    assert giorni - dt.timedelta(minutes=1) < mancano <= giorni


# --- ricerca -----------------------------------------------------------------------------------------

def test_ricerca_nel_titolo_e_nel_testo(utenti, job_completato_di_anna, testo_pronto):
    anna = utenti["anna"]
    altro = testo_pronto(anna, "Verbale della riunione.\nPERCHÉ\nsi è deciso così?", titolo="Bilancio 100% vero")

    def trova(parole):
        return {t["id"] for t in anna.post("/api/testi/cerca", json={"parole": parole}).json()}
    assert trova("perche") == {job_completato_di_anna, altro}             # né maiuscole né accenti; titolo e testo
    assert trova("segreta numero 3") == {job_completato_di_anna}
    assert trova("riunione. perché si") == {altro}                        # anche a cavallo di un a capo
    assert trova("100%") == {altro} and trova("0%_") == set()             # % e _ sono lettere come le altre
    assert trova("00:00:00") == set()                                     # i tempi non sono testo
    assert trova("' OR 1=1 --") == trova("non c'è") == set()
    estratto = anna.post("/api/testi/cerca", json={"parole": "numero 2"}).json()[0]["estratto"]
    assert "frase segreta numero 2" in estratto and "[" not in estratto and len(estratto) <= 182
    assert estratto[0] == estratto[-1] == "…"
    assert set(estratto.strip("…").split()) <= {"frase", "segreta", "numero", "lunghezza", "960000", *"012345"}  # intere
    # all'inizio e alla fine del testo le parole trovate non si perdono
    for parole, atteso in (("verbale", "Verbale della riunione. PERCHÉ si è deciso così?"), ("deciso cosi?", "Verbale")):
        assert anna.post("/api/testi/cerca", json={"parole": parole}).json()[0]["estratto"].startswith(atteso)
    assert anna.post("/api/testi/cerca", json={"parole": " a "}).status_code == 400
    assert anna.post("/api/testi/cerca", json={}).status_code == 400


# --- più testi insieme ----------------------------------------------------------------------------------

def test_zip_nomi_puliti_e_senza_doppioni(utenti, testo_pronto):
    anna = utenti["anna"]
    titoli = ["Lezione", "lezione", "LEZIONE (2)", "../../etc/passwd", "C:\\Windows\\win.ini", "nul", "", "",
              "Perché – così"]
    ids = [testo_pronto(anna, f"testo {i}", titolo=t) for i, t in enumerate(titoli)]
    r = anna.post("/api/testi/scarica", json={"ids": ids})
    assert r.headers["content-type"] == "application/zip" and r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"].startswith("attachment; filename=\"testi 20")
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None
        nomi = z.namelist()
        assert {z.read(n).decode().strip() for n in nomi} == {f"[00:00:00] testo {i}" for i in range(len(titoli))}
    assert len({n.casefold() for n in nomi}) == len(titoli)
    assert not any(c in n for n in nomi for c in '/\\:*?"<>|') and not any(n.startswith(".") for n in nomi)
    assert {"etc passwd.txt", "C Windows win.ini.txt", "_nul.txt", "testo.txt", "testo (2).txt",
            "Perché – così.txt"} < set(nomi)


def test_zip_senza_tempi(utenti, job_completato_di_anna):
    anna = utenti["anna"]
    for tempi in (True, False):
        r = anna.post("/api/testi/scarica", json={"ids": [job_completato_di_anna], "tempi": tempi})
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            testo = z.read("Lezione 3 – perché la derivata.txt").decode()
        assert "frase segreta numero 5" in testo and ("[00:00:00]" in testo) is tempi


def test_eliminati_insieme(utenti, job_completato_di_anna, pool, testo_pronto):
    anna = utenti["anna"]
    resta = testo_pronto(anna)
    r = anna.post("/api/testi/elimina", json={"ids": [job_completato_di_anna, job_completato_di_anna]})
    assert r.json() == [{"id": job_completato_di_anna}]
    assert [t["id"] for t in raccolta(anna)] == [resta]
    with pool.connection() as c:
        assert c.execute("SELECT count(*) AS n FROM job").fetchone()["n"] == 1        # testo e titolo spariti con la riga


@pytest.mark.parametrize("operazione", ["sposta", "conserva", "elimina", "scarica"])
def test_selezioni_non_valide(utenti, operazione, monkeypatch, testo_pronto):
    anna = utenti["anna"]
    monkeypatch.setattr(modulo_app, "SELEZIONE_MAX", 2)
    testo = testo_pronto(anna)
    for ids in (None, [], "tutti", {"id": testo}, [testo] * 3):
        assert anna.post(f"/api/testi/{operazione}", json={"ids": ids}).status_code == 400, ids
    assert anna.post(f"/api/testi/{operazione}", json=[testo]).status_code == 422
    assert len(raccolta(anna)) == 1
