"""Copia dei testi sul drive: contro un piccolo Seafile finto, che risponde come quello vero."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import Cliente, con_cfg

from trascrivo import config, drive
from trascrivo.app import crea_app

CHIAVE = "chiave-di-prova"


@pytest.fixture
def seafile():
    class Finto(BaseHTTPRequestHandler):
        def rispondi(self, dati, stato=200):
            corpo = json.dumps(dati).encode()
            self.send_response(stato)
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def tutto(self):
            corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            u = urlsplit(self.path)
            if self.server.giu:
                return self.rispondi({}, 503)
            if self.headers["Authorization"] != f"Bearer {CHIAVE}":
                return self.rispondi({}, 403)
            if u.path.endswith("/repo-info/"):
                return self.rispondi({"repo_name": "Trascrizioni"})
            if u.path.endswith("/upload-link/"):
                return self.rispondi(self.server.rimanda or f"{self.server.url}/seafhttp/upload-api/abc?replace="
                                     + parse_qs(u.query)["replace"][0])
            if u.path.endswith("/batch-delete-item/"):
                dati = json.loads(corpo)
                for n in dati["dirents"]:
                    del self.server.file[f"{dati['parent_dir']}/{n}".strip("/").replace("//", "/")]
                return self.rispondi({"success": True})
            confine = self.headers["Content-Type"].split("boundary=")[1].encode()
            pezzi = [p.removeprefix(b"\r\n").removesuffix(b"\r\n").split(b"\r\n\r\n", 1) for p in corpo.split(b"--" + confine)[1:-1]]
            campi = {re.search(rb'name="(\w+)"', t)[1].decode(): (t, c) for t, c in pezzi}
            nome = re.search(rb'filename="([^"]*)"', campi["file"][0])[1].decode()
            cartella = campi["relative_path"][1].decode()
            base, n = nome.removesuffix(".txt"), 0
            while campi["replace"][1] == b"0" and f"{cartella}/{nome}".lstrip("/") in self.server.file:
                n += 1
                nome = f"{base} ({n}).txt"
            self.server.file[f"{cartella}/{nome}".lstrip("/")] = campi["file"][1].decode()
            return self.rispondi([{"name": nome, "id": "x", "size": 1}])

        do_GET = do_POST = do_DELETE = tutto

        def log_message(self, *_):
            pass

    s = HTTPServer(("127.0.0.1", 0), Finto)
    s.url, s.file, s.giu, s.rimanda = f"http://127.0.0.1:{s.server_port}", {}, False, None
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()


@pytest.fixture
def con_drive(cfg, seafile):
    return con_cfg(cfg, drive_indirizzo=seafile.url, drive_chiave=CHIAVE, drive_utente="anna@esempio.it")


def svuota(pool, cfg):
    while drive.aggiorna(pool, cfg):
        pass


def test_solo_i_testi_di_un_utente(utenti, testo_pronto, pool, con_drive, seafile):
    anna = utenti["anna"]
    testo_pronto(anna, "ciao a tutti", titolo="Lezione 3 – perché")
    for altro in ("bruno", "admin"):
        testo_pronto(utenti[altro], "privato", titolo="Privato")
    svuota(pool, con_drive)
    assert list(seafile.file) == ["Lezione 3 – perché.txt"] and "ciao a tutti" in seafile.file["Lezione 3 – perché.txt"]
    assert anna.get("/api/testi").json()[0]["sul_drive"] is True
    assert utenti["bruno"].get("/api/testi").json()[0]["sul_drive"] is False
    assert drive.aggiorna(pool, con_drive) is None                          # non si ricopia senza motivo


def test_la_copia_segue_il_testo(utenti, testo_pronto, pool, con_drive, seafile):
    anna, t = utenti["anna"], None
    t = testo_pronto(anna, "prima", titolo="Uno")
    svuota(pool, con_drive)
    anna.correggi(t, righe=["corretto"])
    svuota(pool, con_drive)
    assert len(seafile.file) == 1 and "corretto" in seafile.file["Uno.txt"]
    anna.put(f"/api/job/{t}/titolo", json={"titolo": "Due"})
    svuota(pool, con_drive)
    assert list(seafile.file) == ["Due.txt"]
    p = anna.post("/api/progetti", json={"nome": "Storia: 900"}).json()["id"]
    anna.post("/api/testi/sposta", json={"ids": [t], "progetto": p})
    svuota(pool, con_drive)
    assert list(seafile.file) == ["Storia 900/Due.txt"]
    anna.put(f"/api/progetti/{p}", json={"nome": "Storia"})
    svuota(pool, con_drive)
    assert list(seafile.file) == ["Storia/Due.txt"]
    anna.delete(f"/api/progetti/{p}")
    svuota(pool, con_drive)
    assert list(seafile.file) == ["Due.txt"]
    anna.post("/api/testi/elimina", json={"ids": [t]})
    svuota(pool, con_drive)
    assert list(seafile.file) == ["Due.txt"]                                # la copia resta


def test_stesso_nome_non_si_sovrascrive(utenti, testo_pronto, pool, con_drive, seafile):
    anna = utenti["anna"]
    seafile.file["Verbale.txt"] = "messo a mano"
    a, b = (testo_pronto(anna, x, titolo="Verbale") for x in ("aaa", "bbb"))
    svuota(pool, con_drive)
    assert seafile.file["Verbale.txt"] == "messo a mano" and len(seafile.file) == 3
    anna.correggi(b, righe=["ccc"])
    svuota(pool, con_drive)
    assert len(seafile.file) == 3 and "aaa" in seafile.file["Verbale (1).txt"] and "ccc" in seafile.file["Verbale (2).txt"]


def test_senza_titolo_ha_la_data(utenti, testo_pronto, pool, con_drive, seafile):
    testo_pronto(utenti["anna"], "x")
    svuota(pool, con_drive)
    assert re.fullmatch(r"Trascrizione del \d{4}-\d\d-\d\d \d\d\.\d\d\.txt", next(iter(seafile.file)))


def test_drive_spento_si_riprova(utenti, testo_pronto, pool, con_drive, seafile, worker, caplog):
    testo_pronto(utenti["anna"], "x", titolo="segretissimo")
    worker.cfg, seafile.giu = con_drive, True
    assert worker.copia_sul_drive() is False and worker._drive_da > 0
    seafile.giu = False
    assert worker.copia_sul_drive() is False                                # aspetta il suo momento
    worker._drive_da = 0
    assert worker.copia_sul_drive() is True and len(seafile.file) == 1
    assert "segretissimo" not in caplog.text and CHIAVE not in caplog.text


def test_la_chiave_non_va_ad_altri(utenti, testo_pronto, pool, con_drive, seafile):
    testo_pronto(utenti["anna"], "x")
    seafile.rimanda = "http://altrove.esempio.it/upload"
    assert drive.aggiorna(pool, con_drive) is False
    assert CHIAVE not in repr(con_drive)


def test_senza_chiave_non_si_fa(utenti, testo_pronto, pool, cfg):
    testo_pronto(utenti["anna"], "x")
    assert drive.aggiorna(pool, cfg) is None


def test_la_pagina_lo_sa(cfg, pool, utenti, con_drive):
    app = crea_app(con_drive, pool)
    assert Cliente(app, "anna@esempio.it").get("/api/io").json()["drive"] is True
    assert Cliente(app, "bruno@esempio.it").get("/api/io").json()["drive"] is False


def test_configurazione(monkeypatch, con_drive):
    monkeypatch.setenv("DATABASE_URL", "x")
    assert drive.libreria(con_drive) == "Trascrizioni"
    monkeypatch.setenv("DRIVE_CHIAVE", "abc")
    with pytest.raises(config.ErroreConfigurazione):
        config.carica()
    monkeypatch.setenv("DRIVE_INDIRIZZO", "https://drive.esempio.it/")
    monkeypatch.setenv("DRIVE_UTENTE", "Anna@Esempio.it")
    c = config.carica()
    assert (c.drive_indirizzo, c.drive_utente) == ("https://drive.esempio.it", "anna@esempio.it")
