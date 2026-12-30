"""Account «lavoro»: tutto sparisce dopo un giorno, limiti stretti, un solo giro con Claude. E l'admin che li elimina."""

import pytest
from conftest import PASSWORD, Cliente, con_cfg, crea_utente
from fastapi.testclient import TestClient
from test_agente import LUNGO, con_drive, lavora  # noqa: F401
from test_drive import con_drive as _con_drive  # noqa: F401
from test_drive import disco, seafile  # noqa: F401

from trascrivo import repo, termini
from trascrivo.app import crea_app


def invita(app, admin, email="ditta@esempio.it", **dati):
    token = admin.post("/api/admin/inviti", json={"email": email, **dati}).json()["token"]
    assert TestClient(app).post(f"/api/invito/{token}", json={"termini": termini.VERSIONE, "password": PASSWORD}).status_code == 200
    return Cliente(app, email)


@pytest.fixture
def posto(pool, con_drive, seafile):  # noqa: F811
    """Il servizio con il drive e Claude accesi: (app, admin, account lavoro)."""
    app = crea_app(con_drive, pool)
    if not repo.utente_per_email(pool, "admin@esempio.it"):
        crea_utente(pool, "admin@esempio.it", "admin")
    admin = Cliente(app, "admin@esempio.it")
    return app, admin, invita(app, admin, lavoro=True)


def conta(pool, tabella):
    with pool.connection() as c:
        return c.execute(f"SELECT count(*) AS n FROM {tabella}").fetchone()["n"]


def test_invito(app, utenti):
    ditta = invita(app, utenti["admin"], lavoro=True)
    io = ditta.get("/api/io").json()
    assert io["lavoro"] and io["conservazione_giorni"] == 1 and io["limiti"]["max_job_giorno"] == 5
    assert not io["drive"] and not io["agente"]                               # Claude spento: spento anche qui
    altro = invita(app, utenti["admin"], "altro@esempio.it").get("/api/io").json()
    assert not altro["lavoro"] and altro["conservazione_giorni"] == 7
    assert {u["email"]: u["lavoro"] for u in utenti["admin"].get("/api/admin/utenti").json()}["ditta@esempio.it"]


def test_una_alla_volta_e_cinque_al_giorno(app, utenti, worker, cfg):
    ditta = invita(app, utenti["admin"], lavoro=True)
    for n in range(5):
        job = ditta.carica()
        assert job.status_code == 201
        r = ditta.carica()
        assert r.status_code == 429 and ("alla volta" in r.json()["detail"] or n == 4)
        assert len(list(cfg.cartella_audio.iterdir())) == 1
        worker.esegui_uno()
        assert ditta.delete(f"/api/job/{job.json()['id']}").status_code == 200
    r = ditta.carica()                                                        # cancellarle non ne regala altre
    assert r.status_code == 429 and "5 trascrizioni" in r.json()["detail"]
    assert utenti["anna"].carica().status_code == utenti["anna"].carica().status_code == 201


def test_due_insieme(app, utenti, pool, cfg, monkeypatch):
    """Il secondo file passa il primo controllo, ma non quello che conta."""
    ditta = invita(app, utenti["admin"], lavoro=True)
    assert ditta.carica().status_code == 201
    monkeypatch.setattr(repo, "controlla_libero", lambda *_: None)
    assert ditta.carica().status_code == 429 and conta(pool, "job") == 1
    assert len(list(cfg.cartella_audio.iterdir())) == 1


def test_scade_dopo_un_giorno(app, utenti, pool, testo_pronto):
    ditta = invita(app, utenti["admin"], lavoro=True)
    t, suo = testo_pronto(ditta), testo_pronto(utenti["anna"])
    for dati in ({"ids": [t]}, {"ids": [t], "sempre": False}):
        assert ditta.post("/api/testi/conserva", json=dati).status_code == 403
    with pool.connection() as c:
        c.execute("UPDATE job SET testo_scade_il = testo_scade_il - interval '25 hours'")
        c.execute("INSERT INTO job (proprietario_id, stato, lingua, modello, finito_il) "
                  "SELECT id, 'errore', 'it', 'small', now() - interval '25 hours' FROM utenti")
    repo.pulizia(pool, 7)
    assert ditta.get("/api/testi").json() == ditta.get("/api/job").json() == []
    assert [x["id"] for x in utenti["anna"].get("/api/testi").json()] == [suo]
    assert len(utenti["anna"].get("/api/job").json()) == 1


def test_claude_solo_a_richiesta_e_un_giro(posto, pool, lavora, seafile, testo_pronto):  # noqa: F811
    app, _, ditta = posto
    t, prima = testo_pronto(ditta, LUNGO, titolo="Voce 1"), dict(seafile.file)
    url = f"/api/job/{t}/claude"
    assert lavora.riassumi_uno() is False and ditta.get(f"/api/job/{t}/riassunto").json()["testo"] == ""
    assert ditta.post(url, json={}).json()["chat"] == "attesa"
    assert lavora.riassumi_uno() and lavora.rispondi_uno()
    [voce] = ditta.get("/api/testi").json()
    assert voce["titolo"] == "Consegne di Natale" and voce["ha_riassunto"] and not voce.get("sul_drive")
    r = ditta.get(url).json()
    assert "Berti o Verdi?" in r["messaggi"][0]["testo"] and r["finita"] is False
    assert ditta.post(url, json={}).status_code == 429                        # non si fa ricominciare a vuoto
    lavora.risposta = {**lavora.risposta, "documento": "# Corretto", "azienda": "Ditta", "domande": ["Ancora?"]}
    assert ditta.post(url, json={"testo": "Berti"}).status_code == 200 and lavora.rispondi_uno()
    r = ditta.get(url).json()
    assert r["finita"] is True and "Ancora?" not in r["messaggi"][-1]["testo"]
    assert ditta.get(f"/api/job/{t}/riassunto").json()["testo"] == "# Corretto\n"
    assert ditta.get(f"/api/job/{t}/riassunto?scarica=pdf").content.startswith(b"%PDF")
    for dati in ({"testo": "un'altra"}, {}):
        assert ditta.post(url, json=dati).status_code == 429
    # niente finisce sul drive, nei progetti o nei glossari, e niente di altri arriva a Claude
    assert seafile.file == prima and conta(pool, "progetti") == 0
    assert ditta.post("/api/testi/elimina", json={"ids": [t]}).status_code == 200
    assert conta(pool, "lavorazioni") == conta(pool, "chat_testi") == 0


def test_glossari_separati(posto, pool, con_drive, lavora, testo_pronto):  # noqa: F811
    _, _, ditta = posto
    del_drive = repo.utente_per_email(pool, con_drive.drive_utente) or crea_utente(pool, con_drive.drive_utente)
    with pool.connection() as c:
        c.execute("INSERT INTO progetti (proprietario_id, nome, glossario) VALUES (%s, 'X', 'Segretissimo')", (del_drive["id"],))
    ditta.post(f"/api/job/{testo_pronto(ditta, LUNGO)}/claude", json={})
    lavora.riassumi_uno()
    assert lavora.chiamate and "Segretissimo" not in str(lavora.chiamate) and "'X'" not in str(lavora.chiamate)


def test_dopo_un_errore_si_riprova(posto, lavora, testo_pronto):  # noqa: F811
    from trascrivo import claude
    _, _, ditta = posto
    url = f"/api/job/{testo_pronto(ditta, LUNGO)}/claude"
    ditta.post(url, json={})
    lavora.errore = claude.NonOra("limite")
    assert lavora.riassumi_uno() and lavora.riassumi_uno() is False           # da solo non ci riprova
    assert ditta.get(url).json()["errore"]
    lavora.errore = None
    assert ditta.post(url, json={}).status_code == 200 and lavora.riassumi_uno() and lavora.rispondi_uno()
    ditta.post(url, json={"testo": "Berti"})
    lavora.errore = claude.NonOra("limite")
    lavora.rispondi_uno()
    lavora.errore = None
    assert ditta.post(url, json={}).status_code == 200 and lavora.rispondi_uno()
    assert ditta.get(url).json()["finita"] is True


def test_admin_elimina(app, utenti, pool, cfg, testo_pronto):
    admin, anna = utenti["admin"], utenti["anna"]
    ditta = invita(app, admin, lavoro=True)
    testo_pronto(ditta)
    suo = testo_pronto(anna)
    ditta.post("/api/progetti", json={"nome": "Cliente"})
    assert ditta.carica().status_code == 201
    chi = {u["email"]: u["id"] for u in admin.get("/api/admin/utenti").json()}
    (cfg.cartella_audio / f"u{chi['ditta@esempio.it']}-x.caricamento").write_bytes(b"a meta")
    assert anna.delete(f"/api/admin/utenti/{chi['ditta@esempio.it']}").status_code == 403
    assert admin.delete(f"/api/admin/utenti/{chi['admin@esempio.it']}").status_code == 400
    assert admin.delete(f"/api/admin/utenti/{chi['ditta@esempio.it']}").status_code == 200
    assert admin.delete(f"/api/admin/utenti/{chi['ditta@esempio.it']}").status_code == 404
    assert ditta.get("/api/io").status_code == 401 and not list(cfg.cartella_audio.iterdir())
    assert conta(pool, "job") == 1 and conta(pool, "progetti") == conta(pool, "inviti") == 0
    assert [x["id"] for x in anna.get("/api/testi").json()] == [suo]


def test_eliminato_mentre_trascrive(app, utenti, pool, cfg, worker, monkeypatch):
    ditta = invita(app, utenti["admin"], lavoro=True)
    ditta.carica()
    chi = repo.utente_per_email(pool, "ditta@esempio.it")["id"]
    leggi = worker._leggi
    worker._leggi = lambda f: (utenti["admin"].delete(f"/api/admin/utenti/{chi}"), leggi(f))[1]
    assert worker.esegui_uno() and conta(pool, "job") == conta(pool, "job_segmenti") == 0
    assert not list(cfg.cartella_audio.iterdir()) and not list(cfg.cartella_lavoro.iterdir())


def test_con_claude_spento(pool, con_drive, posto):  # noqa: F811
    app = crea_app(con_cfg(con_drive, agente=False), pool)
    assert not Cliente(app, "ditta@esempio.it").get("/api/io").json()["agente"]
