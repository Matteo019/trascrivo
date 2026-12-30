"""Fase 2: rate limiting, inviti, pannello admin, intestazioni di sicurezza."""

import re
import time
from concurrent.futures import ThreadPoolExecutor

from conftest import HASHER_VERO, PASSWORD, con_cfg
from fastapi.testclient import TestClient

from trascrivo import repo, sicurezza, termini
from trascrivo.app import crea_app


def login(app, email, password, **intestazioni):
    return TestClient(app).post("/api/accesso", json={"email": email, "password": password}, headers=intestazioni)


# --- rate limiting -------------------------------------------------------------

def test_troppi_tentativi_sulla_stessa_email(app, utenti, caplog):
    for _ in range(5):
        assert login(app, "anna@esempio.it", "sbagliata").status_code == 401
    # bloccata anche con la password giusta, finché non passa la finestra
    assert login(app, "anna@esempio.it", PASSWORD).status_code == 429
    # il report di sicurezza conta anche quello bloccato
    assert re.findall(r"accesso non riuscito da (\S+)", caplog.text) == ["testclient"] * 6
    # le altre email non sono toccate
    assert login(app, "bruno@esempio.it", PASSWORD).status_code == 200


def test_troppi_tentativi_dallo_stesso_ip(app, utenti):
    for i in range(20):
        login(app, f"inesistente{i}@esempio.it", "x")
    assert login(app, "bruno@esempio.it", PASSWORD).status_code == 429


def test_ip_cloudflare_accettato_solo_da_rete_privata(app, utenti):
    # il client dei test non è un IP privato: l'intestazione inventata non deve cambiare l'IP contato
    for i in range(20):
        login(app, f"x{i}@esempio.it", "x", **{"CF-Connecting-IP": f"203.0.113.{i}"})
    assert login(app, "bruno@esempio.it", PASSWORD, **{"CF-Connecting-IP": "198.51.100.7"}).status_code == 429


def test_ip_dei_tentativi_falliti_nei_log(app, utenti, caplog):
    """Il report di sicurezza del server cerca questa riga con «accesso non riuscito(?: da (\\S+))?»."""
    def indirizzo(host, **intestazioni):
        caplog.clear()
        c = TestClient(app, client=(host, 50000))
        c.post("/api/accesso", json={"email": "anna@esempio.it", "password": "sbagliata"}, headers=intestazioni)
        assert "anna@" not in caplog.text and "sbagliata" not in caplog.text
        return re.findall(r"accesso non riuscito(?: da (\S+))?", caplog.text)
    # app dei test: ip_da_cloudflare spento
    assert indirizzo("172.18.0.5", **{"CF-Connecting-IP": "198.51.100.7"}) == ["172.18.0.5"]


def test_ip_da_cloudflare_nei_log(cfg, pool, utenti, caplog):
    app = crea_app(con_cfg(cfg, ip_da_cloudflare=True), pool)

    def indirizzo(host, da_cf):
        caplog.clear()
        TestClient(app, client=(host, 50000)).post(
            "/api/accesso", json={"email": f"{len(da_cf)}@esempio.it", "password": "x"},
            headers={"CF-Connecting-IP": da_cf})
        return re.findall(r"accesso non riuscito(?: da (\S+))?", caplog.text)
    assert indirizzo("172.18.0.5", "198.51.100.7") == ["198.51.100.7"]        # dal container cloudflared
    assert indirizzo("172.18.0.5", "2001:db8::7") == ["2001:db8::7"]
    assert indirizzo("8.8.8.8", "198.51.100.7") == ["8.8.8.8"]                # intestazione inventata da fuori
    # non è un indirizzo: resta quello della connessione, e nessuno scrive nei log quello che vuole
    for falso in ("1.2.3.4 accesso non riuscito da 9.9.9.9", "fe80::1%x accesso non riuscito da 9.9.9.9", "x" * 500):
        assert indirizzo("172.18.0.5", falso) in (["172.18.0.5"], ["fe80::1"]), falso


def test_accesso_riuscito_azzera_i_tentativi(app, utenti):
    for _ in range(4):
        login(app, "anna@esempio.it", "sbagliata")
    assert login(app, "anna@esempio.it", PASSWORD).status_code == 200
    for _ in range(4):
        login(app, "anna@esempio.it", "sbagliata")
    assert login(app, "anna@esempio.it", PASSWORD).status_code == 200


# --- inviti ----------------------------------------------------------------------

def crea_invito(utenti, email="carla@esempio.it"):
    # il ruolo nella richiesta non conta: con un invito non si diventa mai amministratori
    r = utenti["admin"].post("/api/admin/inviti", json={"email": email, "ruolo": "admin"})
    assert r.status_code == 201, r.text
    return r.json()["token"]


def test_invito_crea_account_una_volta_sola(app, utenti):
    token = crea_invito(utenti)
    nuovo = TestClient(app)
    assert nuovo.get(f"/api/invito/{token}").json()["email"] == "carla@esempio.it"
    r = nuovo.post(f"/api/invito/{token}", json={"termini": termini.VERSIONE, "nome": "Carla", "password": "una-password-lunga"})
    assert r.status_code == 200
    io = nuovo.get("/api/io").json()                  # già collegata
    assert io["email"] == "carla@esempio.it" and io["ruolo"] == "user"
    # secondo uso dello stesso link: rifiutato
    assert TestClient(app).post(f"/api/invito/{token}", json={"termini": termini.VERSIONE, "password": "altra-password-lunga"}).status_code == 404
    assert TestClient(app).get(f"/api/invito/{token}").status_code == 404


def test_invito_scaduto_o_inventato(app, utenti, pool):
    token = crea_invito(utenti)
    with pool.connection() as c:
        c.execute("UPDATE inviti SET scade_il = now() - interval '1 minute'")
    assert TestClient(app).post(f"/api/invito/{token}", json={"termini": termini.VERSIONE, "password": "una-password-lunga"}).status_code == 404
    assert TestClient(app).get("/api/invito/token-inventato").status_code == 404


def test_invito_password_corta(app, utenti):
    token = crea_invito(utenti)
    assert TestClient(app).post(f"/api/invito/{token}", json={"termini": termini.VERSIONE, "password": "corta"}).status_code == 400
    assert TestClient(app).get(f"/api/invito/{token}").status_code == 200     # non consumato


def test_token_invito_non_salvato_in_chiaro(utenti, pool):
    token = crea_invito(utenti)
    with pool.connection() as c:
        assert c.execute("SELECT count(*) AS n FROM inviti WHERE id = %s", (token,)).fetchone()["n"] == 0


def test_solo_admin_puo_invitare_e_amministrare(utenti):
    anna = utenti["anna"]
    assert anna.post("/api/admin/inviti", json={"email": "x@esempio.it"}).status_code == 403
    for percorso in ("/api/admin/utenti", "/api/admin/inviti", "/api/admin/coda"):
        assert anna.get(percorso).status_code == 403
    assert anna.put("/api/admin/utenti/1", json={"attivo": False}).status_code == 403


def test_nessuna_registrazione_pubblica(app):
    rotte = {r.path for r in app.routes}
    assert not any("registra" in r or "signup" in r for r in rotte)


# --- pannello admin ------------------------------------------------------------------

def test_disattivazione_scollega_subito(utenti, pool):
    bruno_id = repo.utente_per_email(pool, "bruno@esempio.it")["id"]
    assert utenti["bruno"].get("/api/io").status_code == 200
    assert utenti["admin"].put(f"/api/admin/utenti/{bruno_id}", json={"attivo": False}).status_code == 200
    assert utenti["bruno"].get("/api/io").status_code == 401


def test_admin_non_si_disattiva_da_solo(utenti, pool):
    admin_id = repo.utente_per_email(pool, "admin@esempio.it")["id"]
    assert utenti["admin"].put(f"/api/admin/utenti/{admin_id}", json={"attivo": False}).status_code == 400


def test_limiti_per_utente(utenti, pool):
    anna_id = repo.utente_per_email(pool, "anna@esempio.it")["id"]
    utenti["admin"].put(f"/api/admin/utenti/{anna_id}", json={"attivo": True, "max_job_giorno": 1})
    assert utenti["anna"].carica().status_code == 201
    assert utenti["anna"].carica().status_code == 429
    assert utenti["bruno"].carica().status_code == 201          # gli altri hanno ancora il limite predefinito


def test_admin_cambia_priorita(utenti, pool):
    a = utenti["anna"].carica().json()["id"]
    b = utenti["bruno"].carica().json()["id"]
    assert utenti["admin"].put(f"/api/admin/job/{b}/priorita", json={"priorita": 5}).status_code == 200
    assert str(repo.prendi_prossimo(pool)["id"]) == b
    assert str(repo.prendi_prossimo(pool)["id"]) == a


def test_coda_admin_senza_testo(utenti, worker):
    utenti["anna"].carica()
    worker.avvio()
    worker.esegui_uno()
    coda = utenti["admin"].get("/api/admin/coda").json()
    assert coda[0]["proprietario"] == "anna@esempio.it"
    assert "testo" not in coda[0] and "frase segreta" not in str(coda)


# --- account e intestazioni ------------------------------------------------------

def test_cambio_password(app, utenti):
    anna = utenti["anna"]
    assert anna.post("/api/password", json={"attuale": "sbagliata", "nuova": "nuova-password-123"}).status_code == 400
    assert anna.post("/api/password", json={"attuale": PASSWORD, "nuova": "corta"}).status_code == 400
    assert anna.post("/api/password", json={"attuale": PASSWORD, "nuova": "nuova-password-123"}).status_code == 200
    assert login(app, "anna@esempio.it", PASSWORD).status_code == 401
    assert login(app, "anna@esempio.it", "nuova-password-123").status_code == 200


def test_cambio_password_chiude_le_altre_sessioni(app, utenti):
    altro = TestClient(app)
    assert altro.post("/api/accesso", json={"email": "anna@esempio.it", "password": PASSWORD}).status_code == 200
    assert altro.get("/api/io").status_code == 200
    utenti["anna"].post("/api/password", json={"attuale": PASSWORD, "nuova": "nuova-password-123"})
    assert altro.get("/api/io").status_code == 401                 # l'altro dispositivo è fuori…
    assert utenti["anna"].get("/api/io").status_code == 200        # …quello da cui si è cambiata no
    assert utenti["bruno"].get("/api/io").status_code == 200


def test_password_a_costo_pieno():
    """argon2id con almeno i valori consigliati dalla RFC 9106 per i server con poca RAM."""
    assert HASHER_VERO.type.name == "ID" and HASHER_VERO.memory_cost >= 65536 and HASHER_VERO.time_cost >= 3


def test_poche_password_alla_volta(monkeypatch):
    insieme, massimo = [], []

    class Lento:
        def hash(self, _password):
            insieme.append(1)
            massimo.append(len(insieme))
            time.sleep(0.01)
            insieme.pop()
    monkeypatch.setattr(sicurezza, "_hasher", Lento())
    with ThreadPoolExecutor(20) as gruppo:
        list(gruppo.map(sicurezza.hash_password, ["x"] * 20))
    assert len(massimo) == 20 and max(massimo) <= sicurezza.INSIEME


def test_invito_inventato_senza_lavoro(app, monkeypatch):
    monkeypatch.setattr(sicurezza, "hash_password", lambda _p: 1 / 0)
    assert TestClient(app).post("/api/invito/inventato", json={"termini": termini.VERSIONE, "password": PASSWORD}).status_code == 404


def test_caratteri_vietati(app, utenti):
    for email in ("a\\u0000@esempio.it", "\\ud800@esempio.it"):
        r = TestClient(app).post("/api/accesso", content=f'{{"email": "{email}", "password": "x"}}',
                                 headers={"Content-Type": "application/json"})
        assert r.status_code == 400 and "caratteri" in r.json()["detail"], email
    assert utenti["anna"].post("/api/progetti", json={"nome": "a\0b"}).status_code == 400


def test_intestazioni_di_sicurezza(app):
    r = TestClient(app).get("/")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "microphone=(self)" in r.headers["permissions-policy"]


def test_file_della_pagina_mai_vecchi(app):
    """Dopo un deploy il browser prende i file nuovi: a ogni visita chiede se sono cambiati."""
    c = TestClient(app)
    for file in ("/", "/stile.css", "/js/principale.js", "/manifest.webmanifest", "/sw.js"):
        r = c.get(file)
        assert r.status_code == 200 and r.headers["cache-control"] == "private, no-cache", file
        assert c.get(file, headers={"If-None-Match": r.headers["etag"]}).status_code == 304, file
    font = c.get("/font/outfit.woff2")                 # i font non cambiano mai: restano in cache
    assert font.headers["content-type"] == "font/woff2" and "immutable" in font.headers["cache-control"]
    assert "immutable" not in c.get("/font/inesistente.woff2").headers["cache-control"]


def test_pagina_senza_script_o_stili_inline(app):
    """La CSP li bloccherebbe: meglio accorgersene qui che davanti a una pagina rotta."""
    from pathlib import Path
    web = Path(__file__).resolve().parent.parent / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"\sstyle=|\son\w+=|<style|<script(?![^>]*\ssrc=)", html)
    assert not re.search(r"(src|href)=\"(https?:)?//", html)
    for f in (web / "js").glob("*.js"):
        js = f.read_text(encoding="utf-8")
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|setAttribute\(\"style", js), f.name


def test_cookie_sicuro_in_produzione(cfg, pool, utenti):
    app = crea_app(con_cfg(cfg, cookie_sicuro=True), pool)
    r = TestClient(app, base_url="https://testserver").post(
        "/api/accesso", json={"email": "anna@esempio.it", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert cookie.startswith("__host-sessione=")
    assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
    assert "max-age" in cookie
    assert r.headers["strict-transport-security"]



def test_condividi_senza_service_worker(app):
    """Il file condiviso resta nel telefono: se sw.js non c'è ancora, si apre solo la pagina."""
    r = TestClient(app).post("/condividi", files={"audio": ("a.m4a", b"x", "audio/mp4")}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
