"""Titolo, lettura nella pagina, testo in diretta, correzione."""

import logging

import pytest
from fastapi.testclient import TestClient

from trascrivo import app as modulo_app
from trascrivo import formati, repo


def righe(cliente, job, **parametri):
    return cliente.get(f"/api/job/{job}/righe", params=parametri).json()


# --- titolo ----------------------------------------------------------------------

def test_titolo_proposto_e_modificato(utenti):
    anna = utenti["anna"]
    job = anna.carica(titolo="Riunione d'équipe").json()
    assert job["titolo"] == "Riunione d'équipe"
    assert anna.get("/api/job").json()[0]["titolo"] == "Riunione d'équipe"
    r = anna.put(f"/api/job/{job['id']}/titolo", json={"titolo": "  Riunione \n di lunedì  "})
    assert r.json()["titolo"] == "Riunione di lunedì"
    assert anna.get(f"/api/job/{job['id']}").json()["titolo"] == "Riunione di lunedì"
    assert anna.carica().json()["titolo"] == ""                      # senza intestazione: nessun titolo


def test_titolo_limiti_e_caratteri_invisibili(utenti):
    anna = utenti["anna"]
    job = anna.carica(titolo="x" * 5000).json()
    assert len(job["titolo"]) == formati.TITOLO_MAX
    # NUL e mezzi surrogati fermerebbero PostgreSQL; U+202E scrive al contrario e maschera le estensioni
    for sporco in ("a\\u0000b", "a\\ud800b", "a\\u202eb", "a\\u0007b"):
        r = anna.put(f"/api/job/{job['id']}/titolo", content=f'{{"titolo": "{sporco}"}}',
                     headers={"Content-Type": "application/json"})
        assert r.status_code == 200 and r.json()["titolo"] == "ab", sporco


# --- lettura -----------------------------------------------------------------------

def test_testo_in_diretta_mentre_il_worker_lavora(utenti, pool):
    anna = utenti["anna"]
    job = anna.carica().json()["id"]
    assert righe(anna, job) == {"stato": "in_coda", "avanzamento_s": 0, "righe": []}
    preso = repo.prendi_prossimo(pool)
    repo.salva_checkpoint(pool, preso["id"], [(0.0, 4.0, "Buongiorno."), (4.5, 9.0, "Oggi limiti.")], 9.0)
    primo = righe(anna, job)
    assert primo["stato"] == "in_elaborazione" and primo["avanzamento_s"] == 9
    assert primo["righe"] == [{"inizio": 0, "testo": "Buongiorno.", "capoverso": True},
                              {"inizio": 4.5, "testo": "Oggi limiti.", "capoverso": False}]
    # la pagina chiede solo le righe nuove
    repo.salva_checkpoint(pool, preso["id"], [(15.0, 19.0, "Nuovo argomento.")], 19.0)
    assert righe(anna, job, da=2)["righe"] == [{"inizio": 15, "testo": "Nuovo argomento.", "capoverso": True}]
    assert len(righe(anna, job, da=-5)["righe"]) == 3


def test_righe_del_testo_finale(utenti, job_completato_di_anna, pool):
    finale = righe(utenti["anna"], job_completato_di_anna)
    assert finale["stato"] == "completato" and [r["inizio"] for r in finale["righe"]] == [0, 10, 20, 30, 40, 50]
    # un testo salvato prima della migrazione 004 non ha i segmenti: una riga per paragrafo, con la sua ora
    vecchio = "[00:00:00] Primo.\n\n[00:00:12] Secondo paragrafo.\n\n[01:01:40] Terzo.\n\n"
    with pool.connection() as c:
        c.execute("UPDATE job SET segmenti = NULL, testo = %s", (vecchio,))
    assert [(r["inizio"], r["testo"], r["capoverso"]) for r in righe(utenti["anna"], job_completato_di_anna)["righe"]
            ] == [(0, "Primo.", True), (12, "Secondo paragrafo.", True), (3700, "Terzo.", True)]
    # se una riga non ha l'ora non si perde: il testo si mostra intero, senza tempi
    with pool.connection() as c:
        c.execute("UPDATE job SET testo = %s", (f"{vecchio}Nota a margine.",))
    assert righe(utenti["anna"], job_completato_di_anna)["testo"].endswith("Terzo.\n\nNota a margine.")


# --- correzione ----------------------------------------------------------------------

def test_correzione_salvata_ovunque(utenti, job_completato_di_anna):
    anna, url = utenti["anna"], f"/api/job/{job_completato_di_anna}"
    nuove = ["Buongiorno a tutti.", "", "  Oggi   parliamo\ndi limiti. ", "Quarta.", "Quinta.", "Sesta."]
    r = anna.correggi(job_completato_di_anna, righe=nuove)
    assert [(x["inizio"], x["testo"]) for x in r.json()["righe"]][:2] == [
        (0, "Buongiorno a tutti."), (20, "Oggi parliamo di limiti.")]       # la riga vuota è sparita
    assert righe(anna, job_completato_di_anna)["righe"] == r.json()["righe"]
    for formato in ("txt", "srt", "vtt"):
        testo = anna.get(f"{url}/testo", params={"formato": formato}).text
        assert "Oggi parliamo di limiti." in testo and "frase segreta" not in testo, formato
    trovati = anna.post("/api/testi/cerca", json={"parole": "parliamo di"}).json()
    assert [t["id"] for t in trovati] == [job_completato_di_anna]
    assert anna.get("/api/testi").json()[0]["parole"] == 10                 # i conteggi seguono la correzione


def test_correzione_rifiutata(utenti, job_completato_di_anna, monkeypatch):
    anna, job = utenti["anna"], job_completato_di_anna
    for dati in ({"righe": ["una riga in meno"] * 5}, {"righe": [" "] * 6}, {"righe": [1, 2, 3, 4, 5, 6]}, {"testo": "x"}):
        assert anna.correggi(job, **dati).status_code == 400, dati
    monkeypatch.setattr(formati, "TESTO_MAX", 100)
    assert anna.correggi(job, righe=["x" * 20] * 6).status_code == 413
    assert "frase segreta numero 5" in anna.get(f"/api/job/{job}/testo").text        # il testo è rimasto quello


def test_correzioni_da_due_dispositivi(utenti, job_completato_di_anna):
    """Il testo aperto su due dispositivi: chi salva per secondo lo viene a sapere, invece di cancellare le prime."""
    anna, url = utenti["anna"], f"/api/job/{job_completato_di_anna}/testo"
    aperto = righe(anna, job_completato_di_anna)["versione"]
    prima = anna.put(url, json={"righe": ["dal telefono"] * 6, "versione": aperto})
    assert prima.status_code == 200
    assert anna.put(url, json={"righe": ["dal computer"] * 6, "versione": aperto}).status_code == 409
    assert anna.put(url, json={"righe": ["dal computer"] * 6}).status_code == 409
    assert "dal telefono" in anna.get(url).text
    # dallo stesso dispositivo si salva quante volte si vuole: ogni risposta porta la versione nuova
    r = anna.put(url, json={"righe": ["ancora dal telefono"] * 6, "versione": prima.json()["versione"]})
    assert r.status_code == 200 and r.json() == {k: v for k, v in righe(anna, job_completato_di_anna).items() if k != "stato"}


def test_richieste_troppo_grandi_fermate(app, utenti, job_completato_di_anna, monkeypatch):
    anna, url = utenti["anna"], f"/api/job/{job_completato_di_anna}/testo"
    lunga = {"righe": ["x" * 20_000] * 6}
    assert anna.correggi(job_completato_di_anna, **lunga).status_code == 200    # una correzione può essere lunga…
    monkeypatch.setattr(modulo_app, "CORREZIONE_MAX", 100_000)
    assert anna.put(url, json=lunga).status_code == 413                        # …ma non all'infinito
    assert anna.put(url, content=b"[" * 90_000).status_code == 400
    assert anna.carica(b"x" * 500_000).status_code == 201                      # l'audio ha il suo limite
    # il resto è piccolo, anche senza Content-Length (dal tunnel arriva a pezzi) e anche prima dell'accesso
    pezzi = (b"x" * 10_000 for _ in range(20))
    assert TestClient(app).post("/api/accesso", content=pezzi).status_code == 413
    assert anna.post("/api/testi/elimina", json={"ids": ["x" * 100_000]}).status_code == 413


def test_corpi_lunghi_letti_solo_dopo_l_accesso(app, utenti, job_completato_di_anna):
    """Sono oltre ogni limite, ma la risposta è 401: nessuno li ha letti."""
    for metodo, percorso in (("PUT", f"/api/job/{job_completato_di_anna}/testo"), ("POST", "/api/testi"),
                             ("POST", "/api/job")):
        assert TestClient(app).request(metodo, percorso, content=b"x" * 6_000_000).status_code == 401, percorso


def test_testo_non_ancora_pronto(utenti):
    job = utenti["anna"].carica().json()["id"]
    assert utenti["anna"].put(f"/api/job/{job}/testo", json={"righe": []}).status_code == 404
    assert utenti["anna"].get(f"/api/job/{job}/testo", params={"formato": "docx"}).status_code == 404
    assert utenti["anna"].get("/api/testi").json() == []
    for operazione in ("sposta", "conserva", "elimina", "scarica"):
        assert utenti["anna"].post(f"/api/testi/{operazione}", json={"ids": [job]}).status_code == 404, operazione


# --- log --------------------------------------------------------------------------------------

@pytest.mark.parametrize("parola", ["segretissimo", "corretta a mano", "cercata"])
def test_log_senza_titoli_ne_testi(utenti, job_completato_di_anna, caplog, parola):
    caplog.set_level(logging.DEBUG)
    anna, url = utenti["anna"], f"/api/job/{job_completato_di_anna}"
    anna.carica(titolo="titolo segretissimo")
    anna.put(f"{url}/titolo", json={"titolo": "altro titolo segretissimo"})
    assert anna.correggi(job_completato_di_anna, righe=["riga corretta a mano"] * 6).status_code == 200
    anna.importa("un testo corretto a mano, segretissimo", titolo="titolo segretissimo")
    anna.post("/api/testi/cerca", json={"parole": "parola cercata"})
    anna.get(f"{url}/testo", params={"formato": "docx"})
    ids = {"ids": [t["id"] for t in anna.get("/api/testi").json()]}
    for operazione in ("conserva", "scarica", "elimina"):
        assert anna.post(f"/api/testi/{operazione}", json=ids).status_code == 200
    assert "testo corretto" in caplog.text and "testi eliminati: 2" in caplog.text and parola not in caplog.text
