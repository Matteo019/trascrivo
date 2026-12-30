"""I testi sul drive: contro un piccolo Seafile finto, che risponde come quello vero."""

import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit

import pytest
from conftest import Cliente, con_cfg

from trascrivo import config, drive
from trascrivo.app import crea_app

CHIAVE = "chiave-di-prova"
FUORI = "2026-12-20T10:00:00+01:00"


def libero(presi, cartella, nome):
    base, punto, est = nome.rpartition(".") if "." in nome else (nome, "", "")
    n, prova = 0, nome
    while f"{cartella}/{prova}".lstrip("/") in presi:
        n += 1
        prova = f"{base} ({n}){punto}{est}"
    return prova


class Finto(BaseHTTPRequestHandler):
    def rispondi(self, dati, stato=200):
        corpo = dati if isinstance(dati, bytes) else json.dumps(dati).encode()
        self.send_response(stato)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def tutto(self):
        s = self.server
        corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        dove = q.get("path", "").strip("/")
        if s.giu:
            return self.rispondi({}, 503)
        if u.path.startswith("/seafhttp/"):
            assert "Authorization" not in self.headers                 # la chiave serve solo all'elenco
            if u.path.startswith("/seafhttp/files/"):
                return self.rispondi(s.file[unquote(u.path.split("/", 4)[4])])
            return self.carica(corpo)
        if self.headers["Authorization"] != f"Bearer {CHIAVE}":
            return self.rispondi({}, 403)
        cosa = u.path.removeprefix(drive.API).strip("/")
        dati = json.loads(corpo) if corpo else {}
        return getattr(self, f"{self.command.lower()}_{cosa.replace('-', '_')}")(dove, q, dati)

    do_GET = do_POST = do_DELETE = tutto

    def get_repo_info(self, *_):
        self.rispondi({"repo_name": "Trascrizioni"})

    def get_dir(self, dove, q, _):
        s, voci = self.server, []
        for d in s.cartelle:
            sopra, _, nome = d.rpartition("/")
            voci.append({"type": "dir", "parent_dir": f"/{sopra}", "name": nome, "id": "x", "mtime": FUORI})
        for p, b in s.file.items():
            sopra, _, nome = p.rpartition("/")
            voci.append({"type": "file", "parent_dir": f"/{sopra}", "name": nome, "size": len(b), "mtime": FUORI,
                         "id": hashlib.sha256(b).hexdigest()})
        self.rispondi({"dirent_list": [v for v in voci if q.get("recursive") or v["parent_dir"].strip("/") == dove]})

    def get_download_link(self, dove, *_):
        s = self.server
        s.letti += 1
        self.rispondi(s.rimanda or f"{s.url}/seafhttp/files/gettone/{quote(dove)}")

    def get_upload_link(self, _, q, __):
        self.rispondi(self.server.rimanda or f"{self.server.url}/seafhttp/upload-api/abc?replace={q['replace']}")

    def delete_batch_delete_item(self, _, __, dati):
        s = self.server
        for n in dati["dirents"]:
            p = f"{dati['parent_dir'].strip('/')}/{n}".lstrip("/")
            if p in s.cartelle:
                assert not any(f.startswith(f"{p}/") for f in [*s.file, *s.cartelle])
                s.cartelle.discard(p)
            else:
                s.cestino[p] = s.file.pop(p)
        self.rispondi({"success": True})

    def post_dir(self, dove, _, dati):
        s = self.server
        if dati["operation"] == "mkdir":
            assert "/" not in dove or dove.rpartition("/")[0] in s.cartelle
            s.cartelle.add(dove)
        else:
            assert "/" not in dati["newname"]
            nuova = f"{dove.rpartition('/')[0]}/{dati['newname']}".lstrip("/")
            s.cartelle.remove(dove)
            s.cartelle.add(nuova)
            for p in [p for p in s.file if p.startswith(f"{dove}/")]:
                s.file[nuova + p[len(dove):]] = s.file.pop(p)
        self.rispondi({"obj_name": dati.get("newname", dove)})

    def post_file(self, dove, _, dati):
        s = self.server
        cartella, _, nome = dove.rpartition("/")
        if dati["operation"] == "rename":
            nome = dati["newname"]
        else:
            cartella = dati["dst_dir"].strip("/")
            assert not cartella or cartella in s.cartelle
        nome = libero(s.file, cartella, nome)
        s.file[f"{cartella}/{nome}".lstrip("/")] = s.file.pop(dove)
        self.rispondi({"obj_name": nome})

    def carica(self, corpo):
        s = self.server
        confine = self.headers["Content-Type"].split("boundary=")[1].encode()
        pezzi = [p.removeprefix(b"\r\n").removesuffix(b"\r\n").split(b"\r\n\r\n", 1)
                 for p in corpo.split(b"--" + confine)[1:-1]]
        campi = {re.search(rb'name="(\w+)"', t)[1].decode(): (t, c) for t, c in pezzi}
        nome = re.search(rb'filename="([^"]*)"', campi["file"][0])[1].decode()
        cartella = campi["relative_path"][1].decode()
        if campi["replace"][1] == b"0":
            nome = libero(s.file, cartella, nome)
        if cartella:
            s.cartelle.add(cartella)
        dati = campi["file"][1][:5] if s.rovina else campi["file"][1]
        s.file[f"{cartella}/{nome}".lstrip("/")] = dati
        self.rispondi([{"name": nome, "id": hashlib.sha256(dati).hexdigest(), "size": len(dati)}])

    def log_message(self, *_):
        pass


@pytest.fixture
def seafile():
    s = HTTPServer(("127.0.0.1", 0), Finto)
    s.url, s.file, s.cartelle, s.cestino = f"http://127.0.0.1:{s.server_port}", {}, set(), {}
    s.giu, s.rovina, s.rimanda, s.letti = False, False, None, 0
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()


@pytest.fixture
def con_drive(cfg, seafile):
    return con_cfg(cfg, drive_indirizzo=seafile.url, drive_chiave=CHIAVE, drive_utente="anna@esempio.it")


@pytest.fixture
def disco(pool, con_drive):
    return drive.Drive(pool, con_drive)


@pytest.fixture
def anna(utenti, pool, con_drive):
    """Anna ha i testi sul drive, gli altri no."""
    return Cliente(crea_app(con_drive, pool), "anna@esempio.it")


@pytest.fixture
def porta(testo_pronto, anna, disco):
    def fai(contenuto, titolo=""):
        t = testo_pronto(anna, contenuto, titolo=titolo)
        assert disco.porta_uno() is True
        return t
    return fai


def raccolta(c):
    return {t["titolo"]: t for t in c.get("/api/testi").json()}


def riga(pool, t):
    with pool.connection() as c:
        return c.execute("SELECT * FROM job WHERE id = %s", (t,)).fetchone()


def test_il_testo_sta_in_un_posto_solo(porta, anna, pool, seafile, disco):
    t = porta("ciao segretissimo", "Lezione 3 – perché")
    assert list(seafile.file) == ["Lezione 3 – perché.txt"]
    r = riga(pool, t)
    assert (r["testo"], r["segmenti"], r["titolo"], r["testo_unito"], r["testo_cercabile"]) == (None, None, "", None, None)
    voce = raccolta(anna)["Lezione 3 – perché"]
    assert voce["id"] == t and voce["parole"] == 2 and voce["durata_s"] == 10 and voce["testo_scade_il"] is None
    assert anna.get(f"/api/job/{t}/righe").json()["righe"] == [
        {"inizio": 0.0, "testo": "ciao segretissimo", "capoverso": True}]
    assert anna.get(f"/api/job/{t}").json()["titolo"] == "Lezione 3 – perché"
    assert disco.porta_uno() is None


def test_quello_che_si_cambia_qui_cambia_sul_drive(porta, anna, seafile):
    t = porta("prima\nseconda", "Uno")
    assert anna.correggi(t, righe=["corretto\"; x"]).status_code == 200
    assert seafile.file == {"Uno.txt": b'[00:00:00] corretto"; x\n\n'}
    assert anna.put(f"/api/job/{t}/titolo", json={"titolo": "Due: la fine"}).json()["titolo"] == "Due la fine"
    assert list(seafile.file) == ["Due la fine.txt"]
    p = anna.post("/api/progetti", json={"nome": "Storia/900"}).json()["id"]
    assert anna.post("/api/testi/sposta", json={"ids": [t], "progetto": p}).status_code == 200
    assert list(seafile.file) == ["Storia 900/Due la fine.txt"] and raccolta(anna)["Due la fine"]["progetto_id"] == p
    assert anna.put(f"/api/progetti/{p}", json={"nome": "Storia"}).status_code == 200
    assert list(seafile.file) == ["Storia/Due la fine.txt"] and raccolta(anna)["Due la fine"]["progetto_id"] == p
    assert anna.delete(f"/api/progetti/{p}").status_code == 200
    assert list(seafile.file) == ["Due la fine.txt"] and not seafile.cartelle
    assert raccolta(anna)["Due la fine"]["id"] == t and anna.get("/api/progetti").json() == []
    assert anna.post("/api/testi/elimina", json={"ids": [t]}).status_code == 200
    assert not seafile.file and list(seafile.cestino) == ["Due la fine.txt"] and not raccolta(anna)


def test_quello_che_si_cambia_sul_drive_cambia_qui(porta, anna, seafile, pool):
    t = porta("ciao", "Uno")
    seafile.cartelle.add("Lavoro")
    seafile.file["Lavoro/Rinominato da là.txt"] = seafile.file.pop("Uno.txt")
    voce = raccolta(anna)["Rinominato da là"]
    assert voce["id"] == t and voce["durata_s"] == 10                              # è sempre lui
    assert [(p["nome"], p["id"]) for p in anna.get("/api/progetti").json()] == [("Lavoro", voce["progetto_id"])]
    seafile.file["Lavoro/Rinominato da là.txt"] = "[00:00:00] cambiato di là\r\n".encode()
    assert anna.get(f"/api/job/{t}/righe").json()["righe"][0]["testo"] == "cambiato di là"
    assert raccolta(anna)["Rinominato da là"]["parole"] == 3
    seafile.file.clear()
    assert not raccolta(anna) and riga(pool, t) is None and anna.get(f"/api/job/{t}/righe").status_code == 404


def test_un_file_scritto_a_mano(anna, seafile, pool, disco):
    seafile.file["Appunti.txt"] = b"\xef\xbb\xbfprima riga\r\n\r\nseconda riga"
    seafile.file["foto.jpg"] = seafile.file["a/b/troppo sotto.txt"] = seafile.file["ITS/b/c/sotto.txt"] = b"x"
    [voce] = raccolta(anna).values()
    assert voce["titolo"] == "Appunti" and voce["durata_s"] is None and voce["parole"] == 4
    righe = anna.get(f"/api/job/{voce['id']}/righe").json()["righe"]
    assert [(r["inizio"], r["testo"], r["capoverso"]) for r in righe] == [
        (None, "prima riga", True), (None, "seconda riga", True)]
    assert anna.correggi(voce["id"], righe=["prima", "seconda riga"]).status_code == 200
    assert seafile.file["Appunti.txt"] == b"prima\n\nseconda riga\n"                  # niente ore inventate
    assert anna.get(f"/api/job/{voce['id']}/testo?formato=docx").status_code == 200
    assert anna.get("/api/avvisi/ultimo").json() is None                          # non è una trascrizione


def test_corretto_da_tutte_e_due_le_parti(porta, anna, seafile):
    t = porta("prima", "Uno")
    versione = anna.get(f"/api/job/{t}/righe").json()["versione"]
    seafile.file["Uno.txt"] = b"[00:00:00] scritto dal drive\n"
    r = anna.put(f"/api/job/{t}/testo", json={"versione": versione, "righe": ["scritto da qui"]})
    assert r.status_code == 409 and seafile.file["Uno.txt"] == b"[00:00:00] scritto dal drive\n"


def test_cambiato_un_attimo_prima_di_salvare(porta, disco, utenti, pool, seafile):
    from trascrivo import repo
    t, u = porta("prima", "Uno"), repo.utente_per_email(pool, "anna@esempio.it")
    [job] = disco.con_testo(u, [t])
    seafile.file["Uno.txt"] = b"dal drive"
    assert disco.salva(u, job, "da qui") is False and seafile.file["Uno.txt"] == b"dal drive"


def test_ricerca_e_zip(porta, anna):
    t = porta("si parla del Perché delle cose", "Uno")
    porta("altro", "Perche no")
    trovati = {r["id"]: r["estratto"] for r in anna.post("/api/testi/cerca", json={"parole": "PERCHE"}).json()}
    assert len(trovati) == 2 and trovati[t] == "si parla del Perché delle cose"
    ids = [x["id"] for x in raccolta(anna).values()]
    r = anna.post("/api/testi/scarica", json={"ids": ids})
    assert r.status_code == 200 and b"Uno.txt" in r.content and b"Perche no.txt" in r.content


def test_non_si_rilegge_senza_motivo(porta, anna, seafile):
    porta("ciao", "Uno")
    raccolta(anna)
    anna.post("/api/testi/cerca", json={"parole": "ciao"})
    prima = seafile.letti
    for _ in range(3):
        raccolta(anna)
        anna.post("/api/testi/cerca", json={"parole": "ciao"})
    assert seafile.letti == prima


def test_stesso_nome_non_si_sovrascrive(porta, anna, seafile):
    seafile.file["Verbale.txt"] = b"messo a mano"
    porta("aaa", "Verbale")
    assert seafile.file["Verbale.txt"] == b"messo a mano" and b"aaa" in seafile.file["Verbale (1).txt"]
    assert set(raccolta(anna)) == {"Verbale", "Verbale (1)"}


def test_senza_titolo_ha_la_data(porta, seafile):
    porta("x")
    assert re.fullmatch(r"Trascrizione del \d{4}-\d\d-\d\d \d\d\.\d\d\.txt", next(iter(seafile.file)))


def test_gli_altri_non_c_entrano(porta, anna, utenti, testo_pronto, pool, con_drive, seafile, disco):
    t = porta("privato di anna", "Uno")
    bruno = Cliente(crea_app(con_drive, pool), "bruno@esempio.it")
    admin = Cliente(crea_app(con_drive, pool), "admin@esempio.it")
    suo = testo_pronto(bruno, "privato di bruno", titolo="Di Bruno")
    assert disco.porta_uno() is None and list(seafile.file) == ["Uno.txt"]
    for altro in (bruno, admin):
        assert "Uno" not in raccolta(altro)
        assert altro.get(f"/api/job/{t}/righe").status_code == 404
        assert altro.get(f"/api/job/{t}/testo").status_code == 404
        assert altro.correggi(t, righe=["x"]).status_code == 404
        assert altro.put(f"/api/job/{t}/titolo", json={"titolo": "x"}).status_code == 404
        assert altro.delete(f"/api/job/{t}").status_code == 404
        for cosa in ("elimina", "sposta", "scarica", "conserva"):
            assert altro.post(f"/api/testi/{cosa}", json={"ids": [t]}).status_code == 404
        assert altro.post("/api/testi/cerca", json={"parole": "privato di anna"}).json() == []
    assert "Uno" not in admin.get(f"/api/job/{t}").text
    assert anna.get(f"/api/job/{suo}/righe").status_code == 404 and list(seafile.file) == ["Uno.txt"]
    assert "Di Bruno" in raccolta(bruno)
    assert anna.get("/api/io").json()["drive"] is True and bruno.get("/api/io").json()["drive"] is False


def test_drive_spento(testo_pronto, anna, pool, con_drive, seafile, worker, caplog):
    t = testo_pronto(anna, "x", titolo="segretissimo")
    worker.cfg, worker.drive, seafile.giu = con_drive, drive.Drive(pool, con_drive), True
    assert worker.porta_sul_drive() is False and worker._drive_da > 0
    assert riga(pool, t)["testo"] and riga(pool, t)["testo_scade_il"] is None        # aspetta qui, e non scade
    assert anna.get("/api/testi").status_code == 503
    seafile.giu = False
    assert "segretissimo" in raccolta(anna) and not seafile.file                        # intanto si vede lo stesso
    assert worker.porta_sul_drive() is False                                          # aspetta il suo momento
    worker._drive_da = 0
    assert worker.porta_sul_drive() is True and list(seafile.file) == ["segretissimo.txt"]
    assert "segretissimo" not in caplog.text and CHIAVE not in caplog.text


def test_arrivato_male_resta_nel_database(testo_pronto, anna, pool, disco, seafile):
    t = testo_pronto(anna, "un testo lungo", titolo="Uno")
    seafile.rovina = True
    assert disco.porta_uno() is False
    assert "un testo lungo" in riga(pool, t)["testo"] and not seafile.file


def test_progetto_non_rinominato_se_il_drive_e_giu(porta, anna, seafile):
    p = anna.post("/api/progetti", json={"nome": "Storia"}).json()["id"]
    seafile.giu = True
    assert anna.put(f"/api/progetti/{p}", json={"nome": "Altro"}).status_code == 503
    assert anna.delete(f"/api/progetti/{p}").status_code == 503
    assert [x["nome"] for x in anna.get("/api/progetti").json()] == ["Storia"]


def test_la_chiave_non_va_ad_altri(testo_pronto, anna, disco, seafile, con_drive):
    testo_pronto(anna, "x")
    for altrove in ("http://altrove.esempio.it/upload", seafile.url.replace("http:", "https:") + "/x",
                    seafile.url.replace("//", "//finto@")):
        seafile.rimanda = altrove
        assert disco.porta_uno() is False
    assert CHIAVE not in repr(con_drive)


def test_senza_chiave_restano_nel_database(utenti, testo_pronto, pool, cfg):
    testo_pronto(utenti["anna"], "x", titolo="Uno")
    assert drive.Drive(pool, cfg).porta_uno() is None and "Uno" in raccolta(utenti["anna"])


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
