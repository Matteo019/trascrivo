"""Ore in cui gli accessi sono chiusi."""

import datetime as dt
import re

import pytest
from conftest import PASSWORD, Cliente, con_cfg, crea_utente
from fastapi.testclient import TestClient

from trascrivo import config, orari, repo, sicurezza, termini
from trascrivo.app import crea_app

NOTTE = (0, 9)


def a_roma(testo, fold=0):
    return dt.datetime.fromisoformat(testo).replace(tzinfo=orari.ROMA, fold=fold)


@pytest.mark.parametrize("quando, chiuso", [
    ("2026-12-26 23:59:59", False), ("2026-12-27 00:00:00", True), ("2026-12-27 08:59:59", True), ("2026-12-27 09:00:00", False),
    ("2027-07-01 00:00:00", True), ("2027-07-01 09:00:00", False),          # d'estate vale l'ora legale, non quella del server
])
def test_da_mezzanotte_alle_nove(quando, chiuso):
    adesso = a_roma(quando).astimezone(dt.UTC)
    stato = orari.stato(NOTTE, adesso)
    assert stato["aperti"] is not chiuso
    if chiuso:
        assert stato["riapre"] == "9:00" and stato["durata_s"] == 9 * 3600
        assert orari.stato(NOTTE, adesso + dt.timedelta(seconds=stato["mancano_s"])) == {"aperti": True}
        assert not orari.stato(NOTTE, adesso + dt.timedelta(seconds=stato["mancano_s"] - 1))["aperti"]


def test_la_notte_del_cambio_ora():
    # 28 marzo 2027: le 2 diventano le 3, la notte è lunga 8 ore. 31 ottobre: 10 ore
    assert orari.stato(NOTTE, a_roma("2027-03-28 00:00"))["mancano_s"] == 8 * 3600
    assert orari.stato(NOTTE, a_roma("2027-10-31 00:00"))["mancano_s"] == 10 * 3600


def test_a_cavallo_di_mezzanotte_e_sempre_aperto():
    sera = (22, 6)
    assert [orari.stato(sera, a_roma(f"2026-12-26 {o}:30"))["aperti"] for o in ("21", "22", "23", "00", "05", "06")] == [True, False, False, False, False, True]
    assert orari.stato(sera, a_roma("2026-12-26 22:00"))["mancano_s"] == 8 * 3600
    assert orari.stato((20, 24), a_roma("2026-12-26 23:00")) == {"aperti": False, "riapre": "0:00", "mancano_s": 3600, "durata_s": 4 * 3600}
    assert orari.stato(None) == {"aperti": True}


def test_impostazione(monkeypatch):
    for valore, atteso in (("", None), ("0-9", (0, 9)), (" 22 - 6 ", (22, 6)), ("20-24", (20, 24))):
        monkeypatch.setenv("ACCESSI_CHIUSI", valore)
        assert config._ore("ACCESSI_CHIUSI") == atteso
    for sbagliato in ("9", "0-25", "24-9", "9-9", "0-24", "notte", "0-9-12", "-1-5"):
        monkeypatch.setenv("ACCESSI_CHIUSI", sbagliato)
        with pytest.raises(config.ErroreConfigurazione, match="intervallo di ore"):
            config._ore("ACCESSI_CHIUSI")


def test_di_notte_non_si_entra_ma_chi_e_dentro_resta(cfg, pool, utenti, caplog):
    ora = dt.datetime.now(orari.ROMA).hour
    chiusa = crea_app(con_cfg(cfg, accessi_chiusi=(ora, (ora + 2) % 24)), pool)
    c = TestClient(chiusa)
    assert c.get("/api/accessi").json()["aperti"] is False

    giusta = c.post("/api/accesso", json={"email": "anna@esempio.it", "password": PASSWORD})
    assert giusta.status_code == 403 and "Riapertura alle" in giusta.json()["detail"] and not giusta.cookies
    for _ in range(8):                                 # rifiutate prima della password: non contano come tentativi
        assert c.post("/api/accesso", json={"email": "anna@esempio.it", "password": "sbagliata"}).status_code == 403
    assert re.findall(r"accesso di notte rifiutato da (\S+)", caplog.text) == ["testclient"] * 9
    assert "accesso non riuscito" not in caplog.text and "anna@" not in caplog.text

    token = sicurezza.nuovo_token()
    repo.crea_invito(pool, repo.utente_per_email(pool, "admin@esempio.it"), sicurezza.impronta(token), "nuova@esempio.it", "user", 7)
    assert c.get(f"/api/invito/{token}").status_code == 200
    assert c.post(f"/api/invito/{token}", json={"termini": termini.VERSIONE, "nome": "N", "password": PASSWORD}).status_code == 403

    # la sessione aperta di giorno vale anche di notte: stesso cookie, applicazione chiusa ai nuovi
    dentro = TestClient(chiusa, cookies=dict(utenti["anna"].http.cookies))
    assert dentro.get("/api/io").json()["email"] == "anna@esempio.it"
    csrf = dentro.get("/api/io").json()["csrf"]
    assert dentro.post("/api/progetti", json={"nome": "Di notte"}, headers={"X-CSRF": csrf}).status_code == 200
    assert dentro.post("/api/uscita").status_code == 200

    # di giorno l'invito è ancora buono, e nessuno è rimasto bloccato per i tentativi della notte
    aperta = crea_app(con_cfg(cfg, accessi_chiusi=((ora + 2) % 24, (ora + 3) % 24)), pool)
    assert TestClient(aperta).post(f"/api/invito/{token}", json={"termini": termini.VERSIONE, "nome": "N", "password": PASSWORD}).status_code == 200
    assert Cliente(aperta, "anna@esempio.it").get("/api/accessi").json() == {"aperti": True}


def test_senza_impostazione_si_entra_sempre(app, pool):
    crea_utente(pool, "carla@esempio.it")
    assert TestClient(app).get("/api/accessi").json() == {"aperti": True}
    Cliente(app, "carla@esempio.it")
