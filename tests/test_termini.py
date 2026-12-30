"""Privacy e termini: si leggono senza account, si accettano nell'invito e di nuovo se cambiano."""

from pathlib import Path

from conftest import PASSWORD, Cliente, con_cfg
from fastapi.testclient import TestClient

from trascrivo import repo, termini
from trascrivo.app import crea_app

PAGINA = (Path(__file__).parent.parent / "web" / "privacy.html").read_text(encoding="utf-8")


def test_pagina_pubblica_e_versione(cfg, pool):
    c = TestClient(crea_app(con_cfg(cfg, titolare_nome="Tizio", titolare_contatto="t@esempio.it"), pool))
    assert c.get("/privacy.html").status_code == 200
    assert c.get("/api/informazioni").json() == {"nome": "Tizio", "contatto": "t@esempio.it", "giorni": 7}
    assert f'data-versione="{termini.VERSIONE}"' in PAGINA                    # la data in pagina e quella accettata
    assert "[" not in PAGINA and "BOZZA" not in PAGINA                         # niente parti da completare
    assert "Claude" not in PAGINA and "Modalità privata" not in PAGINA         # riguardano solo il titolare


def test_invito_solo_accettando(app, utenti, pool):
    token = utenti["admin"].post("/api/admin/inviti", json={"email": "carla@esempio.it"}).json()["token"]
    c = TestClient(app)
    assert c.get(f"/api/invito/{token}").json()["termini"] == termini.VERSIONE
    for dati in ({}, {"termini": True}, {"termini": "2020-01-01"}):
        assert c.post(f"/api/invito/{token}", json={"password": PASSWORD, **dati}).status_code == 400
    assert repo.utente_per_email(pool, "carla@esempio.it") is None
    assert c.post(f"/api/invito/{token}", json={"password": PASSWORD, "termini": termini.VERSIONE}).status_code == 200
    carla = repo.utente_per_email(pool, "carla@esempio.it")
    assert carla["termini"] == termini.VERSIONE and carla["termini_il"]
    assert c.get("/api/testi").status_code == 200
    elenco = {u["email"]: u["termini_il"] for u in utenti["admin"].get("/api/admin/utenti").json()}
    assert elenco["carla@esempio.it"]


def test_se_cambiano_si_riaccettano(app, utenti, pool, monkeypatch, testo_pronto):
    anna, t = utenti["anna"], testo_pronto(utenti["anna"])
    monkeypatch.setattr(termini, "VERSIONE", "2030-01-01")
    io = anna.get("/api/io").json()
    assert io["da_accettare"] and io["termini"] == "2030-01-01"
    assert anna.get("/api/testi").status_code == anna.carica().status_code == 403
    assert anna.get(f"/api/job/{t}/testo").status_code == 403
    assert anna.post("/api/termini", json={"termini": "2026-12-30"}).status_code == 400
    assert TestClient(app).post("/api/termini", json={"termini": "2030-01-01"}).status_code == 401
    assert anna.post("/api/termini", json={"termini": "2030-01-01"}).status_code == 200
    assert not anna.get("/api/io").json()["da_accettare"]
    assert [x["id"] for x in anna.get("/api/testi").json()] == [t]
    assert utenti["admin"].get("/api/testi").status_code == 200                # il titolare non accetta i suoi termini
    assert not Cliente(app, "admin@esempio.it").get("/api/io").json()["da_accettare"]


def test_si_puo_uscire_senza_accettare(utenti, monkeypatch):
    monkeypatch.setattr(termini, "VERSIONE", "2030-01-01")
    assert utenti["anna"].post("/api/uscita").status_code == 200
    assert utenti["anna"].get("/api/io").status_code == 401
