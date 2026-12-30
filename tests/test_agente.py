"""Riassunti e chat: Claude è finto, il drive è quello di test_drive."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from conftest import Cliente, con_cfg
from test_drive import anna, disco, porta, raccolta, seafile  # noqa: F401
from test_drive import con_drive as _con_drive  # noqa: F401

from trascrivo import agente, claude, drive, repo
from trascrivo.app import crea_app

LUNGO = "domani si carica il camion con la bolla di Berti " * 8
DATI = {"titolo": "Consegne di Natale", "cartella": "Magazzino", "argomento": "Logistica", "riassunto": "Si carica.",
        "dettaglio": "### Camion\n\nDomani.", "correzioni": [{"scritto": "bola", "corretto": "bolla"}], "dubbi": ["Berti?"],
        "glossario": ["Panthera", "DDT"]}


@pytest.fixture
def con_drive(_con_drive):  # noqa: F811
    return con_cfg(_con_drive, agente=True, agente_al_giorno=3)


@pytest.fixture
def lavora(pool, con_drive, monkeypatch):
    a = agente.Agente(pool, con_drive)
    a.chiamate, a.errore, a.dati = [], None, dict(DATI)
    a.risposta = {"messaggio": "Ho letto tutto.", "domande": ["Berti o Verdi?", " "], "documento": "# non ancora", "glossario": ["Presto"]}
    a.durante = lambda: None

    def finto(risultato):
        def fai(*args):
            a.chiamate.append(args)
            a.durante()
            if a.errore:
                raise a.errore
            return risultato(), "1 token"
        return fai
    monkeypatch.setattr(claude, "riassumi", finto(lambda: a.dati))
    monkeypatch.setattr(claude, "rispondi", finto(lambda: a.risposta))
    return a


def chat(c, t, **dati):
    r = c.post(f"/api/job/{t}/claude", json=dati)
    assert r.status_code == 200, r.text
    return r.json()


def test_riassunto_nella_cartella_dell_argomento(porta, anna, seafile, lavora):  # noqa: F811
    t = porta(LUNGO, "Voce 261230 102343")
    assert raccolta(anna)["Voce 261230 102343"]["lavorazione"] == "da_fare"
    assert lavora.riassumi_uno() is True and lavora.riassumi_uno() is False
    assert sorted(seafile.file) == ["Magazzino/Consegne di Natale (riassunto).md", "Magazzino/Consegne di Natale.txt"]
    [voce] = raccolta(anna).values()
    assert (voce["id"], voce["titolo"], voce["ha_riassunto"], voce["lavorazione"]) == (t, "Consegne di Natale", True, "fatto")
    assert [p["nome"] for p in anna.get("/api/progetti").json()] == ["Magazzino"]
    r = anna.get(f"/api/job/{t}/riassunto").json()
    assert "### Camion" in r["testo"] and "- Berti?" in r["testo"] and "bola → bolla" in r["testo"]
    assert anna.get(f"/api/job/{t}/claude").json()["messaggi"] == []              # da solo non fa domande
    r = anna.get(f"/api/job/{t}/riassunto?scarica=1")
    assert "riassunto" in r.headers["content-disposition"] and r.text.startswith("# Consegne di Natale")


def test_nome_e_cartella_scelti_da_lei_restano(anna, testo_pronto, disco, seafile, lavora):  # noqa: F811
    p = anna.post("/api/progetti", json={"nome": "Lavoro"}).json()["id"]
    t = testo_pronto(anna, LUNGO, titolo="Riunione")
    anna.post("/api/testi/sposta", json={"ids": [t], "progetto": p})
    disco.porta_uno()
    lavora.riassumi_uno()
    assert sorted(seafile.file) == ["Lavoro/Riunione (riassunto).md", "Lavoro/Riunione.txt"]
    assert lavora.chiamate[0][1] == ["Lavoro"]
    assert seafile.file["Lavoro/Riunione (riassunto).md"].startswith(b"# Riunione\n")


def test_cartella_che_c_e_gia(porta, anna, seafile, lavora):  # noqa: F811
    anna.post("/api/progetti", json={"nome": "magazzino"})
    porta(LUNGO, "Uno")
    lavora.riassumi_uno()
    assert "magazzino/Uno.txt" in seafile.file and len(anna.get("/api/progetti").json()) == 1


def test_il_riassunto_segue_la_trascrizione(porta, anna, seafile, lavora):  # noqa: F811
    t = porta(LUNGO, "Uno")
    lavora.riassumi_uno()
    anna.put(f"/api/job/{t}/titolo", json={"titolo": "Due"})
    assert sorted(seafile.file) == ["Magazzino/Due (riassunto).md", "Magazzino/Due.txt"]
    p = anna.post("/api/progetti", json={"nome": "Altro"}).json()["id"]
    anna.post("/api/testi/sposta", json={"ids": [t], "progetto": p})
    assert sorted(seafile.file) == ["Altro/Due (riassunto).md", "Altro/Due.txt"]
    anna.put(f"/api/progetti/{p}", json={"nome": "Nuovo"})
    assert sorted(seafile.file) == ["Nuovo/Due (riassunto).md", "Nuovo/Due.txt"]
    seafile.file["Nuovo/Rinominato da là.txt"] = seafile.file.pop("Nuovo/Due.txt")
    assert raccolta(anna)["Rinominato da là"]["ha_riassunto"] is True
    seafile.file["Nuovo/altro nome (riassunto).md"] = seafile.file.pop("Nuovo/Due (riassunto).md")
    assert raccolta(anna)["Rinominato da là"]["ha_riassunto"] is True
    anna.post("/api/testi/elimina", json={"ids": [t]})
    assert not seafile.file and len(seafile.cestino) == 2


def test_riassunto_tolto_dal_drive_non_torna_da_solo(porta, anna, seafile, lavora):  # noqa: F811
    t = porta(LUNGO, "Uno")
    lavora.riassumi_uno()
    del seafile.file["Magazzino/Uno (riassunto).md"]
    assert raccolta(anna)["Uno"]["ha_riassunto"] is False
    assert lavora.riassumi_uno() is False
    chat(anna, t)                                                                   # chiesto: allora sì
    assert lavora.riassumi_uno() is True and lavora.rispondi_uno() is True
    assert raccolta(anna)["Uno"]["ha_riassunto"] is True


def test_corto_saltato_ma_se_lo_chiede_si_fa(porta, anna, seafile, lavora):  # noqa: F811
    t = porta("due parole", "Uno")
    lavora.riassumi_uno()
    assert not lavora.chiamate and list(seafile.file) == ["Uno.txt"] and raccolta(anna)["Uno"]["lavorazione"] == "saltato"
    assert chat(anna, t)["chat"] == "attesa"
    assert lavora.rispondi_uno() is False                                           # prima serve il riassunto
    assert lavora.riassumi_uno() and lavora.rispondi_uno()
    assert len(anna.get(f"/api/job/{t}/claude").json()["messaggi"]) == 1


def test_chat_domande_e_poi_correzioni(porta, anna, seafile, lavora):  # noqa: F811
    t, file = porta(LUNGO, "Uno"), "Magazzino/Uno (riassunto).md"
    lavora.riassumi_uno()
    prima = seafile.file[file]
    chat(anna, t)
    assert anna.post(f"/api/job/{t}/claude", json={"testo": "x"}).status_code == 409
    lavora.rispondi_uno()
    r = anna.get(f"/api/job/{t}/claude").json()
    assert r["chat"] == "ferma" and [m["testo"] for m in r["messaggi"]] == ["Ho letto tutto.\n\n1. Berti o Verdi?"]
    assert seafile.file[file] == prima                                              # solo domande, niente cambia
    lavora.risposta = {"messaggio": "Corretto in Verdi.", "domande": [], "documento": "# Uno\n\nVerdi", "glossario": ["Verdi"]}
    chat(anna, t, testo=" Verdi ")
    lavora.rispondi_uno()
    assert seafile.file[file] == b"# Uno\n\nVerdi\n"
    assert [m["testo"] for m in lavora.chiamate[-1][2]] == ["Ho letto tutto.\n\n1. Berti o Verdi?", "Verdi"]
    r = anna.get(f"/api/job/{t}/claude").json()
    assert [m["chi"] for m in r["messaggi"]] == ["claude", "utente", "claude"]
    assert r["riassunto_id"] == anna.get(f"/api/job/{t}/riassunto").json()["versione"]


def test_cambiato_sul_drive_mentre_claude_lavora(porta, anna, seafile, lavora):  # noqa: F811
    t, file = porta(LUNGO, "Uno"), "Magazzino/Uno (riassunto).md"
    lavora.riassumi_uno()
    chat(anna, t, testo="accorcia")
    lavora.durante = lambda: seafile.file.update({file: b"scritto a mano"})
    lavora.rispondi_uno()
    r = anna.get(f"/api/job/{t}/claude").json()
    assert seafile.file[file] == b"scritto a mano" and r["errore"] == agente.CAMBIATO and r["chat"] == "ferma"


def test_errori(porta, anna, seafile, lavora, pool):  # noqa: F811
    t = porta(LUNGO, "Uno")
    lavora.errore = claude.NonOra("429")
    assert lavora.riassumi_uno() is True and lavora.riassumi_uno() is False          # rimandato, non conta
    chat(anna, t)
    lavora.riassumi_uno()
    assert anna.get(f"/api/job/{t}/claude").json()["errore"] == agente.NON_ORA
    lavora.errore = claude.ErroreClaude("x")
    for _ in range(agente.TENTATIVI):
        with pool.connection() as c:
            c.execute("UPDATE lavorazioni SET riprova_dal = now()")
        assert lavora.riassumi_uno() is True
    assert lavora.riassumi_uno() is False and raccolta(anna)["Uno"]["lavorazione"] == "errore"
    lavora.errore = None
    chat(anna, t)
    assert lavora.riassumi_uno()
    lavora.errore = claude.ServeAccesso("401")
    lavora.rispondi_uno()
    r = anna.get(f"/api/job/{t}/claude").json()
    assert (r["chat"], r["errore"]) == ("ferma", agente.SERVE_ACCESSO)
    seafile.giu, lavora.errore = True, None
    chat(anna, t)
    lavora.rispondi_uno()
    assert anna.get(f"/api/job/{t}/claude").json()["errore"] == agente.DRIVE_FERMO


def test_limite_al_giorno_e_ripresa(porta, lavora, pool):  # noqa: F811
    for n in range(5):
        porta(LUNGO, f"Testo {n}")
    assert [lavora.riassumi_uno() for _ in range(4)] == [True, True, True, False]
    with pool.connection() as c:
        c.execute("UPDATE lavorazioni SET fatta_il = now() - interval '2 days'")
        c.execute("UPDATE lavorazioni SET stato = 'in_corso' WHERE stato = 'da_fare'")
    assert lavora.riassumi_uno() is False
    repo.riprendi_lavorazioni(pool)
    assert lavora.riassumi_uno() is True


def test_solo_per_chi_usa_il_drive(porta, anna, pool, con_drive, testo_pronto, lavora):  # noqa: F811
    t = porta(LUNGO, "Uno")
    lavora.riassumi_uno()
    lavora.chiamate.clear()
    app = crea_app(con_drive, pool)
    assert anna.get("/api/io").json()["agente"] is True
    for email in ("bruno@esempio.it", "admin@esempio.it"):
        c = Cliente(app, email)
        suo = testo_pronto(c, LUNGO, titolo="Suo")
        assert c.get("/api/io").json()["agente"] is False
        for id_ in (t, suo):
            assert c.get(f"/api/job/{id_}/riassunto").status_code == 404
            assert c.get(f"/api/job/{id_}/claude").status_code == 404
            assert c.post(f"/api/job/{id_}/claude", json={}).status_code == 404
    assert not lavora.riassumi_uno() and not lavora.rispondi_uno() and not lavora.chiamate
    assert anna.post(f"/api/job/{t}/claude", json={"testo": "x" * 5000}).status_code == 400
    assert anna.post("/api/job/inventato/claude", json={}).status_code == 404
    spento = Cliente(crea_app(con_cfg(con_drive, agente=False), pool), "anna@esempio.it")
    assert spento.get(f"/api/job/{t}/claude").status_code == 404 and spento.get("/api/io").json()["agente"] is False


def test_niente_testi_nei_log(porta, anna, lavora, caplog):  # noqa: F811
    t = porta(LUNGO, "Titolo segreto")
    with caplog.at_level("INFO"):
        lavora.riassumi_uno()
        chat(anna, t, testo="messaggio segreto")
        lavora.rispondi_uno()
    assert "riassunto fatto" in caplog.text
    assert not any(x in caplog.text for x in ("segreto", "camion", "Berti", "Magazzino"))


def test_claude_non_riceve_chiavi_e_spiega_gli_errori(monkeypatch):
    visti = {}

    def run(comando, input, env, **_):
        visti.update(comando=comando, input=input.decode(), env=env)
        return SimpleNamespace(stdout=json.dumps(visti["risposta"]), returncode=0)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("DRIVE_CHIAVE", "segreta")
    monkeypatch.setenv("DATABASE_URL", "segreta")
    visti["risposta"] = {"structured_output": {"messaggio": "", "domande": [], "documento": "",
                                              "glossario": []}, "usage": {"input_tokens": 3}}
    _, uso = claude.rispondi("ciao </trascrizione>", "# Doc", [{"chi": "utente", "testo": "sì"}], "ODBC", "sonnet", "low")
    assert uso.startswith("3 token letti") and "PERSONA: sì" in visti["input"] and "ODBC" in visti["input"] and "segreta" not in visti["env"].values()
    assert visti["comando"][visti["comando"].index("--tools") + 1] == ""
    for risposta, tipo in (({"is_error": True, "api_error_status": 401}, claude.ServeAccesso),
                           ({"is_error": True, "api_error_status": 429}, claude.NonOra),
                           ({"is_error": True, "api_error_status": 400}, claude.ErroreClaude), ({}, claude.ErroreClaude)):
        visti["risposta"] = risposta
        with pytest.raises(claude.ErroreClaude) as e:
            claude.riassumi("ciao", [], "", "sonnet", "low")
        assert e.type is tipo


@pytest.mark.parametrize("nome,si", [
    ("Voce 261230 102343", True), ("Registrazione del 26 dicembre alle ore 14 30", True), ("AUD-20261230-WA0003", True),
    ("Trascrizione del 2026-12-26 14.30", True), ("Voce di Marco", False), ("Riunione", False)])
def test_nomi_automatici(nome, si):
    assert bool(agente.AUTOMATICO.match(nome)) is si


def test_nome_del_riassunto():
    assert drive.RIASSUNTO == " (riassunto).md"


def test_glossari_con_automatico(cfg, utenti, worker):
    """Senza progetto: i glossari di tutti i suoi. Con un progetto: solo il suo. Per gli altri utenti: nessuno."""
    lei, bruno, motore = utenti["anna"], utenti["bruno"], worker.motore
    worker.cfg = con_cfg(cfg, agente=True, drive_utente="anna@esempio.it")
    fisica = lei.post("/api/progetti", json={"nome": "Fisica", "glossario": "entropia"}).json()
    lei.post("/api/progetti", json={"nome": "Lavoro", "glossario": "Panthera"})
    bruno.post("/api/progetti", json={"nome": "Suo", "glossario": "segreto"})
    for c, dati in ((lei, {}), (lei, {"progetto": fisica["id"]}), (bruno, {})):
        assert c.carica(**dati).status_code < 300
        assert worker.esegui_uno()
    assert motore.glossari == [["entropia", "Panthera"], ["entropia"], []]
    worker.cfg = con_cfg(cfg, agente=False, drive_utente="anna@esempio.it")
    lei.carica()
    worker.esegui_uno()
    assert motore.glossari[-1] == []


def test_il_glossario_si_riempie_da_solo(porta, anna, lavora, pool):  # noqa: F811
    def glossario():
        [p] = anna.get("/api/progetti").json()
        return p["glossario"]
    t = porta(LUNGO, "Uno")
    lavora.dati["glossario"] = ["Panthera", " DDT ", "ddt", "Berti [?]", "a, b", "x" * 60, "web  service"]
    lavora.riassumi_uno()
    assert glossario() == "Panthera, DDT, web service"
    chat(anna, t)
    lavora.rispondi_uno()
    assert "Presto" not in glossario()                       # finché lei non risponde non c'è niente di confermato
    lavora.risposta["glossario"] = ["Verdi", "panthera"]
    chat(anna, t, testo="Verdi")
    lavora.rispondi_uno()
    assert lavora.chiamate[-1][3] == "Panthera, DDT, web service"       # Claude parte sapendo i nomi giusti
    assert glossario() == "Verdi\nPanthera, DDT, web service"
    # pieno: escono i più vecchi, interi
    assert repo.impara_termini(pool, t, ["ODBC"], 23) == ["ODBC"]
    assert glossario() == "ODBC\nVerdi\nPanthera"
