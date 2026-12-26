"""Avvisi a pagina chiusa e utilizzi per l'amministratore."""

import base64
import json
import time

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from trascrivo import avvisi

TELEFONO = "https://fcm.googleapis.com/fcm/send/abc:123"


@pytest.fixture
def consegne(monkeypatch):
    """Quello che partirebbe verso i servizi di notifica. `risposta` la sceglie il test."""
    fatte = []

    def consegna(endpoint, intestazioni):
        fatte.append((endpoint, intestazioni))
        if isinstance(consegna.risposta, Exception):
            raise consegna.risposta
        return consegna.risposta
    consegna.risposta, consegna.fatte = 201, fatte
    monkeypatch.setattr(avvisi, "_consegna", consegna)
    return consegna


def _da_b64(testo):
    return base64.urlsafe_b64decode(testo + "=" * (-len(testo) % 4))


def test_avviso_a_chi_ha_caricato(utenti, worker, consegne):
    anna, bruno = utenti["anna"], utenti["bruno"]
    assert anna.post("/api/avvisi", json={"endpoint": TELEFONO}).status_code == 200
    bruno.post("/api/avvisi", json={"endpoint": f"{TELEFONO}bruno"})
    assert anna.get("/api/avvisi/ultimo").json() is None
    job = anna.carica(titolo="segreto").json()["id"]
    worker.avvio()
    worker.esegui_uno()
    [(endpoint, intestazioni)] = consegne.fatte
    assert endpoint == TELEFONO and "segreto" not in str(intestazioni) and intestazioni["Content-Length"] == "0"
    assert anna.get("/api/avvisi/ultimo").json() == {"id": job, "stato": "completato"}
    assert bruno.get("/api/avvisi/ultimo").json() is None
    # la firma vale con la chiave data alla pagina, ed è per quel servizio soltanto
    token, chiave = intestazioni["Authorization"].removeprefix("vapid t=").split(", k=")
    assert chiave == anna.get("/api/io").json()["chiave_avvisi"]
    corpo, firma = token.rsplit(".", 1)
    dati, grezza = json.loads(_da_b64(corpo.split(".")[1])), _da_b64(firma)
    assert dati["aud"] == "https://fcm.googleapis.com" and time.time() < dati["exp"] < time.time() + 24 * 3600
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _da_b64(chiave)).verify(
        encode_dss_signature(int.from_bytes(grezza[:32], "big"), int.from_bytes(grezza[32:], "big")),
        corpo.encode(), ec.ECDSA(hashes.SHA256()))


def test_avviso_anche_se_va_male_ma_non_se_annullato(utenti, worker, consegne):
    anna = utenti["anna"]
    anna.post("/api/avvisi", json={"endpoint": TELEFONO})
    worker._converti = lambda *_: (_ for _ in ()).throw(RuntimeError("rotto"))
    anna.carica()
    worker.avvio()
    worker.esegui_uno()
    assert len(consegne.fatte) == 1 and anna.get("/api/avvisi/ultimo").json()["stato"] == "errore"
    anna.post(f"/api/job/{anna.carica().json()['id']}/annulla")
    worker.esegui_uno()
    assert len(consegne.fatte) == 1


@pytest.mark.parametrize("esito", [410, OSError("rete giù")])
def test_la_coda_non_si_ferma_per_un_avviso(utenti, worker, consegne, esito, pool):
    anna, consegne.risposta = utenti["anna"], esito
    anna.post("/api/avvisi", json={"endpoint": TELEFONO})
    anna.carica()
    worker.avvio()
    assert worker.esegui_uno() and len(anna.get("/api/testi").json()) == 1
    with pool.connection() as c:                      # 410: il dispositivo non li vuole più
        assert c.execute("SELECT count(*) AS n FROM avvisi").fetchone()["n"] == (0 if esito == 410 else 1)


def test_uscendo_gli_avvisi_si_spengono(utenti, worker, consegne):
    for spegni in (lambda c: c.delete("/api/avvisi"), lambda c: c.post("/api/uscita")):
        anna = utenti["anna"]
        anna.post("/api/avvisi", json={"endpoint": TELEFONO})
        anna.carica()
        spegni(anna)
        worker.avvio()
        worker.esegui_uno()
    assert consegne.fatte == []


@pytest.mark.parametrize("endpoint", [
    "http://fcm.googleapis.com/x", "https://localhost/x", "https://192.168.0.1/", "https://fcm.googleapis.com:8443/x",
    "https://fcm.googleapis.com.altro.it/x", "https://fcm.googleapis.com@altro.it/x", "https://altro.it/fcm.googleapis.com",
    "https://fcm.googleapis.com/a\r\nX: 1", "https://fcm.googleapis.com/" + "x" * 2000, "", "https://[::1", None,
])
def test_solo_servizi_di_notifica_veri(utenti, endpoint):
    """Altrimenti chiunque potrebbe far bussare il server dove vuole, anche dentro la rete di casa."""
    assert utenti["anna"].post("/api/avvisi", json={"endpoint": endpoint}).status_code == 400


def test_utilizzi_restano_quando_i_testi_spariscono(utenti, job_completato_di_anna):
    anna = utenti["anna"]
    anna.post("/api/testi/elimina", json={"ids": [job_completato_di_anna]})
    righe = {u["email"]: u for u in utenti["admin"].get("/api/admin/utenti").json()}
    sua = righe["anna@esempio.it"]
    assert (sua["file_mese"], sua["file_totali"], sua["secondi_mese"], sua["testi"], sua["spazio"]) == (1, 1, 120, 0, 0)
    assert sua["ultimo_uso"] and righe["bruno@esempio.it"]["file_totali"] == 0
    assert "hash_password" not in sua and "Lezione" not in str(righe)
