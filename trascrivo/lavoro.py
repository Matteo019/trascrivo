"""
Gli account «lavoro», nella pagina «Modalità privata», per dati che non devono restare: testo, riassunto e chat si
cancellano dopo un giorno. Una trascrizione alla volta, Claude solo se lo si chiede e un solo giro di domande per testo.
"""

import hashlib

from psycopg_pool import ConnectionPool

from . import repo

GIORNI = 1
JOB_GIORNO = 5                   # se l'admin non ne ha scelto un altro


class Archivio:
    """I riassunti nel database, con le stesse funzioni di drive.Drive che usa l'agente."""

    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    def con_testo(self, utente: dict, ids: list) -> list[dict]:
        return [t for i in ids if (t := repo.job_con_testo(self.pool, utente, i))]

    def con_riassunto(self, utente: dict, job_id) -> dict | None:
        r = repo.riassunto_qui(self.pool, utente, job_id)
        return r and {**r, "cartella": ""}

    def scrivi_riassunto(self, utente: dict, job_id, testo: str, da_id: str | None) -> bool:
        return repo.scrivi_riassunto_qui(self.pool, utente, job_id, testo,
                                         hashlib.sha256(testo.encode()).hexdigest()[:40], da_id)

    def metti_in_ordine(self, utente: dict, job_id, titolo: str, _argomento: str):
        if titolo:
            repo.rinomina_job(self.pool, utente, job_id, titolo)
