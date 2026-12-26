"""
Avvisi a fine lavoro, anche con la pagina chiusa (Web Push).
Il messaggio passa dal servizio di notifiche del browser (Google, Mozilla, Apple o Microsoft) ed è vuoto: dice solo
«svegliati». Il testo dell'avviso lo chiede poi il dispositivo a questo server, con la sessione dell'utente.
"""

import base64
import http.client
import json
import logging
import re
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from psycopg_pool import ConnectionPool

from . import repo

log = logging.getLogger(__name__)

# L'indirizzo lo manda il browser: si accettano solo i servizi veri, altrimenti il server busserebbe dove vuole altri
SERVIZI = re.compile(r"(fcm\.googleapis\.com|jmt17\.google\.com|[a-z0-9.-]+\.push\.services\.mozilla\.com"
                     r"|[a-z0-9.-]+\.notify\.windows\.com|[a-z0-9.-]+\.push\.apple\.com)")
CONSEGNA_ENTRO_S = 24 * 3600      # telefono spento: dopo un giorno l'avviso non serve più
FIRMA_VALE_S = 12 * 3600


def indirizzo_valido(endpoint: str) -> bool:
    try:
        u = urlsplit(endpoint)
        return (u.scheme == "https" and u.port is None and u.username is None and len(endpoint) <= 2000
                and endpoint.isascii() and endpoint.isprintable() and " " not in endpoint
                and SERVIZI.fullmatch(u.hostname or "") is not None)
    except ValueError:
        return False


def _b64(dati: bytes) -> str:
    return base64.urlsafe_b64encode(dati).rstrip(b"=").decode()


def _chiave(pool: ConnectionPool) -> ec.EllipticCurvePrivateKey:
    """La chiave con cui il server si presenta: nasce al primo uso e resta nel database."""
    pem = repo.impostazione(pool, "chiave_avvisi", lambda: ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode())
    return serialization.load_pem_private_key(pem.encode(), None)


def _pubblica(chiave: ec.EllipticCurvePrivateKey) -> str:
    return _b64(chiave.public_key().public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint))


def chiave_pubblica(pool: ConnectionPool) -> str:
    return _pubblica(_chiave(pool))


def firma(chiave: ec.EllipticCurvePrivateKey, endpoint: str, sito: str) -> str:
    """Intestazione Authorization (VAPID, RFC 8292)."""
    u = urlsplit(endpoint)
    corpo = {"aud": f"https://{u.netloc}", "exp": int(time.time()) + FIRMA_VALE_S, "sub": sito}
    da_firmare = ".".join(_b64(json.dumps(x, separators=(",", ":")).encode())
                          for x in ({"typ": "JWT", "alg": "ES256"}, corpo))
    r, s = decode_dss_signature(chiave.sign(da_firmare.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={da_firmare}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={_pubblica(chiave)}"


def _consegna(endpoint: str, intestazioni: dict) -> int:
    """Lo stato della risposta. http.client non segue i rimandi: si parla solo con il servizio controllato."""
    u = urlsplit(endpoint)
    connessione = http.client.HTTPSConnection(u.hostname, timeout=10)
    try:
        connessione.request("POST", u.path + (f"?{u.query}" if u.query else ""), body=b"", headers=intestazioni)
        return connessione.getresponse().status
    finally:
        connessione.close()


def manda(pool: ConnectionPool, job_id):
    """Sveglia i dispositivi di chi ha caricato il job. Un avviso che non parte non deve mai fermare la coda."""
    try:
        dispositivi = repo.avvisi_di_job(pool, job_id)
        chiave = _chiave(pool) if dispositivi else None
    except Exception as exc:  # noqa: BLE001
        log.warning("job %s: avvisi non preparati (%s)", job_id, type(exc).__name__)
        return
    for d in dispositivi:
        try:
            stato = _consegna(d["endpoint"], {
                "Authorization": firma(chiave, d["endpoint"], d["sito"]), "TTL": str(CONSEGNA_ENTRO_S),
                "Urgency": "high", "Topic": "fine", "Content-Length": "0"})
            if stato in (404, 410):              # il dispositivo non li vuole più
                repo.togli_avviso(pool, d["endpoint"])
            log.info("job %s: avviso, risposta %s", job_id, stato)
        except Exception as exc:  # noqa: BLE001
            log.warning("job %s: avviso non partito (%s)", job_id, type(exc).__name__)
