"""
Tutte le query. L'isolamento tra utenti passa da qui e solo da qui:
ogni lettura o modifica di un job o progetto filtra per proprietario (o ruolo admin, dove ammesso).
Un oggetto di un altro utente non «esiste»: le funzioni restituiscono None e l'API risponde 404.
"""

import datetime as dt
from uuid import UUID

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .db import CANALE_AGENTE, CANALE_CODA
from .pipeline import elenco_termini

STATI_ATTIVI = ("in_coda", "in_elaborazione")
PRIORITA_ADMIN = 10
PRIORITA_UTENTE = 0


class Limite(Exception):
    """Un account «lavoro» ha già usato quello che può: il messaggio lo legge la persona."""

# metadati di un job, visibili anche all'admin: mai il testo (colonne testo e segmenti), il titolo, che spesso
# è il nome del file, o il nome del progetto: dicono già di cosa si parla. Quelli li legge solo il proprietario.
_CAMPI_JOB = ("j.id, j.proprietario_id, j.progetto_id, j.stato, j.priorita, j.lingua, j.modello, j.durata_s, "
              "j.avanzamento_s, j.errore, j.creato_il, j.iniziato_il, j.finito_il, j.testo_scade_il")


def _uuid(valore) -> UUID | None:
    try:
        return valore if isinstance(valore, UUID) else UUID(str(valore))
    except ValueError:
        return None


def _admin(utente: dict) -> bool:
    return utente["ruolo"] == "admin"


# --- utenti -----------------------------------------------------------------

def crea_utente(pool: ConnectionPool, email: str, nome: str, hash_password: str, ruolo: str) -> dict:
    with pool.connection() as c:
        return c.execute("INSERT INTO utenti (email, nome, hash_password, ruolo) VALUES (lower(%s), %s, %s, %s) "
                         "RETURNING *", (email.strip(), nome, hash_password, ruolo)).fetchone()


def utente_per_email(pool: ConnectionPool, email: str) -> dict | None:
    with pool.connection() as c:
        return c.execute("SELECT * FROM utenti WHERE email = lower(%s)", (email.strip(),)).fetchone()


def accetta_termini(pool: ConnectionPool, utente_id: int, versione: str):
    with pool.connection() as c:
        c.execute("UPDATE utenti SET termini = %s, termini_il = now() WHERE id = %s", (versione, utente_id))


def aggiorna_hash(pool: ConnectionPool, utente_id: int, hash_password: str):
    with pool.connection() as c:
        c.execute("UPDATE utenti SET hash_password = %s WHERE id = %s", (hash_password, utente_id))


# --- sessioni ---------------------------------------------------------------

def crea_sessione(pool: ConnectionPool, id_hash: str, utente_id: int, csrf: str, ore: int):
    with pool.connection() as c:
        c.execute("DELETE FROM sessioni WHERE scade_il < now()")
        c.execute("INSERT INTO sessioni (id, utente_id, csrf, scade_il) "
                  "VALUES (%s, %s, %s, now() + make_interval(hours => %s))", (id_hash, utente_id, csrf, ore))


def utente_da_sessione(pool: ConnectionPool, id_hash: str) -> dict | None:
    """Utente attivo della sessione non scaduta, con il token CSRF della sessione."""
    with pool.connection() as c:
        return c.execute("SELECT u.id, u.email, u.nome, u.ruolo, u.max_mb, u.max_minuti, u.max_job_giorno, "
                         "u.lavoro, u.termini, s.csrf FROM sessioni s JOIN utenti u ON u.id = s.utente_id "
                         "WHERE s.id = %s AND s.scade_il > now() AND u.attivo", (id_hash,)).fetchone()


def elimina_sessione(pool: ConnectionPool, id_hash: str):
    with pool.connection() as c:
        c.execute("DELETE FROM sessioni WHERE id = %s", (id_hash,))


def chiudi_altre_sessioni(pool: ConnectionPool, utente_id: int, id_hash: str):
    with pool.connection() as c:
        c.execute("DELETE FROM sessioni WHERE utente_id = %s AND id <> %s", (utente_id, id_hash))


def segna_uso(pool: ConnectionPool, utente_id: int):
    with pool.connection() as c:
        c.execute("UPDATE utenti SET ultimo_uso = now() WHERE id = %s", (utente_id,))


# --- avvisi a fine lavoro ------------------------------------------------------

def impostazione(pool: ConnectionPool, nome: str, crea) -> str:
    """Il valore salvato; la prima volta lo crea. Se due processi arrivano insieme vince il primo."""
    leggi = "SELECT valore FROM impostazioni WHERE nome = %s"
    with pool.connection() as c:
        riga = c.execute(leggi, (nome,)).fetchone()
        if riga is None:
            c.execute("INSERT INTO impostazioni (nome, valore) VALUES (%s, %s) ON CONFLICT DO NOTHING", (nome, crea()))
            riga = c.execute(leggi, (nome,)).fetchone()
    return riga["valore"]


def attiva_avvisi(pool: ConnectionPool, id_hash: str, endpoint: str, sito: str):
    """Un dispositivo per volta per sessione: se il browser cambia indirizzo, quello vecchio non serve più."""
    with pool.connection() as c, c.transaction():
        c.execute("DELETE FROM avvisi WHERE sessione_id = %s AND endpoint <> %s", (id_hash, endpoint))
        c.execute("INSERT INTO avvisi (endpoint, sessione_id, sito) VALUES (%s, %s, %s) ON CONFLICT (endpoint) "
                  "DO UPDATE SET sessione_id = EXCLUDED.sessione_id, sito = EXCLUDED.sito", (endpoint, id_hash, sito))


def spegni_avvisi(pool: ConnectionPool, id_hash: str):
    with pool.connection() as c:
        c.execute("DELETE FROM avvisi WHERE sessione_id = %s", (id_hash,))


def togli_avviso(pool: ConnectionPool, endpoint: str):
    with pool.connection() as c:
        c.execute("DELETE FROM avvisi WHERE endpoint = %s", (endpoint,))


def avvisi_di_job(pool: ConnectionPool, job_id: UUID) -> list[dict]:
    """I dispositivi ancora collegati di chi ha caricato il job."""
    with pool.connection() as c:
        return c.execute("SELECT a.endpoint, a.sito FROM avvisi a JOIN sessioni s ON s.id = a.sessione_id "
                         "JOIN utenti u ON u.id = s.utente_id JOIN job j ON j.proprietario_id = u.id "
                         "WHERE j.id = %s AND s.scade_il > now() AND u.attivo", (job_id,)).fetchall()


def ultimo_finito(pool: ConnectionPool, utente: dict) -> dict | None:
    with pool.connection() as c:
        return c.execute("SELECT id, stato FROM job WHERE proprietario_id = %s AND stato IN ('completato', 'errore') "
                         "AND finito_il IS NOT NULL ORDER BY finito_il DESC LIMIT 1", (utente["id"],)).fetchone()


# --- progetti ---------------------------

def progetti_di(pool: ConnectionPool, utente: dict) -> list[dict]:
    with pool.connection() as c:
        return c.execute("SELECT id, nome, glossario FROM progetti WHERE proprietario_id = %s ORDER BY nome",
                         (utente["id"],)).fetchall()


def crea_progetto(pool: ConnectionPool, utente: dict, nome: str, glossario: str = "") -> dict:
    with pool.connection() as c:
        return c.execute("INSERT INTO progetti (proprietario_id, nome, glossario) VALUES (%s, %s, %s) "
                         "ON CONFLICT (proprietario_id, nome) DO UPDATE SET nome = EXCLUDED.nome "
                         "RETURNING id, nome, glossario", (utente["id"], nome, glossario)).fetchone()


def aggiorna_progetto(pool: ConnectionPool, utente: dict, progetto_id: int, nome: str, glossario: str) -> dict | None:
    with pool.connection() as c:
        return c.execute("UPDATE progetti SET nome = %s, glossario = %s WHERE id = %s AND proprietario_id = %s "
                         "RETURNING id, nome, glossario", (nome, glossario, progetto_id, utente["id"])).fetchone()


def impara_termini(pool: ConnectionPool, job_id: UUID, termini: list[str], massimo: int) -> list[str]:
    """Aggiunge i termini nuovi in cima al glossario del progetto del testo: Whisper ne legge solo l'inizio."""
    with pool.connection() as c:
        p = c.execute("SELECT id, glossario FROM progetti WHERE id = (SELECT progetto_id FROM job WHERE id = %s) "
                      "FOR UPDATE", (job_id,)).fetchone()
        if p is None:
            return []
        noti = {t.casefold() for t in elenco_termini(p["glossario"])}
        nuovi = []
        for t in termini:
            if t.casefold() not in noti:
                noti.add(t.casefold())
                nuovi.append(t)
        if nuovi:
            intero = f"{', '.join(nuovi)}\n{p['glossario']}".strip()
            if len(intero) > massimo:                       # i più vecchi escono, mai una parola a metà
                intero = intero[:max(intero.rfind(s, 0, massimo) for s in ",\n")]
            c.execute("UPDATE progetti SET glossario = %s WHERE id = %s", (intero, p["id"]))
        return nuovi


def elimina_progetto(pool: ConnectionPool, utente: dict, progetto_id: int) -> bool:
    """I testi dentro restano, senza progetto (ON DELETE SET NULL)."""
    with pool.connection() as c:
        return c.execute("DELETE FROM progetti WHERE id = %s AND proprietario_id = %s",
                         (progetto_id, utente["id"])).rowcount == 1


def _progetto_suo(c, utente: dict, progetto_id: int | None) -> bool:
    return progetto_id is None or c.execute("SELECT 1 FROM progetti WHERE id = %s AND proprietario_id = %s",
                                            (progetto_id, utente["id"])).fetchone() is not None


# --- job: lato utente -------------------------------------------------------

def job_creati_oggi(pool: ConnectionPool, utente: dict) -> int:
    """Trascrizioni nelle ultime 24 ore. Per gli account «lavoro» quelle di oggi, anche se già cancellate."""
    with pool.connection() as c:
        if utente["lavoro"]:
            return c.execute("SELECT coalesce(sum(file), 0)::int AS n FROM consumi WHERE utente_id = %s "
                             "AND giorno = current_date", (utente["id"],)).fetchone()["n"]
        return c.execute("SELECT count(*) AS n FROM job WHERE proprietario_id = %s "
                         "AND modello <> '' AND creato_il > now() - interval '1 day'", (utente["id"],)).fetchone()["n"]


def una_alla_volta(c, utente: dict):
    if utente["lavoro"] and c.execute("SELECT 1 FROM job WHERE proprietario_id = %s AND stato = ANY(%s) LIMIT 1",
                                      (utente["id"], list(STATI_ATTIVI))).fetchone():
        raise Limite("È consentita una sola trascrizione per volta: attendere il completamento di quella in corso.")


def controlla_libero(pool: ConnectionPool, utente: dict):
    with pool.connection() as c:
        una_alla_volta(c, utente)


def crea_job(pool: ConnectionPool, utente: dict, job_id: UUID, progetto_id: int | None, lingua: str, modello: str,
             durata_s: float, titolo: str = "") -> dict | None:
    """
    None se il progetto non è dell'utente. I job dell'admin hanno priorità più alta.
    L'ID lo sceglie il chiamante: il file audio deve essere già al suo posto quando il worker viene svegliato.
    """
    priorita = PRIORITA_ADMIN if _admin(utente) else PRIORITA_UTENTE
    with pool.connection() as c, c.transaction():
        if not _progetto_suo(c, utente, progetto_id):
            return None
        # due file mandati insieme: il secondo aspetta qui e poi trova il primo
        c.execute("SELECT 1 FROM utenti WHERE id = %s FOR UPDATE", (utente["id"],))
        una_alla_volta(c, utente)
        riga = c.execute("INSERT INTO job (id, proprietario_id, progetto_id, priorita, lingua, modello, durata_s, "
                         "titolo) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                         (job_id, utente["id"], progetto_id, priorita, lingua, modello, durata_s, titolo)).fetchone()
        c.execute("INSERT INTO consumi (utente_id, giorno, file, secondi) VALUES (%s, current_date, 1, %s) "
                  "ON CONFLICT (utente_id, giorno) DO UPDATE SET file = consumi.file + 1, "
                  "secondi = consumi.secondi + EXCLUDED.secondi", (utente["id"], durata_s))
        c.execute("SELECT pg_notify(%s, '')", (CANALE_CODA,))
    return job_visibile(pool, utente, riga["id"])


def elenco_job(pool: ConnectionPool, utente: dict) -> list[dict]:
    """
    La coda dell'utente: lavori in attesa (con la posizione), in corso, non riusciti o annullati.
    Quelli completati stanno nella raccolta.
    """
    with pool.connection() as c:
        return c.execute(
            f"SELECT {_CAMPI_JOB}, j.titolo, "
            "CASE WHEN j.stato = 'in_coda' THEN ("
            "  SELECT count(*) FROM job a WHERE a.stato IN ('in_coda', 'in_elaborazione') AND a.id <> j.id "
            "  AND (a.stato = 'in_elaborazione' OR a.priorita > j.priorita "
            "       OR (a.priorita = j.priorita AND a.creato_il < j.creato_il))) END AS davanti "
            "FROM job j WHERE j.proprietario_id = %s AND j.stato <> 'completato' "
            "ORDER BY j.creato_il DESC LIMIT 200", (utente["id"],)).fetchall()


def job_visibile(pool: ConnectionPool, utente: dict, job_id) -> dict | None:
    """Metadati di un job: del proprietario (con il titolo), oppure di chiunque per l'admin (stato e assistenza)."""
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c:
        return c.execute(f"SELECT {_CAMPI_JOB}, CASE WHEN j.proprietario_id = %s THEN j.titolo END AS titolo "
                         "FROM job j WHERE j.id = %s AND (j.proprietario_id = %s OR %s)",
                         (utente["id"], uid, utente["id"], _admin(utente))).fetchone()


def job_con_testo(pool: ConnectionPool, utente: dict, job_id) -> dict | None:
    """Il contenuto lo può leggere solo il proprietario, anche se è admin di qualcun altro."""
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c:
        return c.execute("SELECT id, titolo, testo, segmenti, durata_s FROM job WHERE id = %s "
                         "AND proprietario_id = %s AND stato = 'completato' AND testo IS NOT NULL",
                         (uid, utente["id"])).fetchone()


def job_in_diretta(pool: ConnectionPool, utente: dict, job_id) -> dict | None:
    """Un job non ancora completato e i segmenti che il worker ha già salvato: come il testo, solo al proprietario."""
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c:
        job = c.execute("SELECT id, stato, avanzamento_s FROM job WHERE id = %s AND proprietario_id = %s "
                        "AND stato <> 'completato'", (uid, utente["id"])).fetchone()
    return {**job, "segmenti": segmenti_salvati(pool, uid)} if job else None


def salva_testo(pool: ConnectionPool, utente: dict, job_id: UUID, testo: str, segmenti: list) -> bool:
    with pool.connection() as c:
        return c.execute("UPDATE job SET testo = %s, segmenti = %s "
                         "WHERE id = %s AND proprietario_id = %s AND stato = 'completato' AND testo IS NOT NULL",
                         (testo, Jsonb(segmenti), job_id, utente["id"])).rowcount == 1


def rinomina_job(pool: ConnectionPool, utente: dict, job_id, titolo: str) -> dict | None:
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c:
        return c.execute("UPDATE job SET titolo = %s WHERE id = %s AND proprietario_id = %s "
                         "AND drive_percorso IS NULL RETURNING id, titolo",
                         (titolo, uid, utente["id"])).fetchone()


def annulla_job(pool: ConnectionPool, utente: dict, job_id) -> dict | None:
    """Annulla un job in coda o in elaborazione: il proprietario i suoi, l'admin tutti."""
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c, c.transaction():
        riga = c.execute("UPDATE job SET stato = 'annullato', finito_il = now() "
                         "WHERE id = %s AND stato IN ('in_coda', 'in_elaborazione') "
                         "AND (proprietario_id = %s OR %s) RETURNING id",
                         (uid, utente["id"], _admin(utente))).fetchone()
        if riga:
            c.execute("DELETE FROM job_segmenti WHERE job_id = %s", (uid,))
        return riga


def elimina_job(pool: ConnectionPool, utente: dict, job_id) -> dict | None:
    """Elimina un job concluso del proprietario (riga e, a carico del chiamante, i file)."""
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c:
        return c.execute("DELETE FROM job WHERE id = %s AND proprietario_id = %s "
                         "AND stato NOT IN ('in_coda', 'in_elaborazione') AND drive_percorso IS NULL RETURNING id",
                         (uid, utente["id"])).fetchone()


# --- raccolta: i testi finiti ------------------------------------------------
# Le operazioni su più testi ricevono gli ID scelti nella pagina: quelli di un altro utente, inventati o già
# scaduti semplicemente non ci sono, e si lavora sugli altri.

_CAMPI_TESTO = ("j.id, j.titolo, j.progetto_id, j.creato_il, j.durata_s, j.lingua, j.parole, j.dimensione, "
                "j.testo_scade_il")
_MIEI = "id = ANY(%s) AND proprietario_id = %s AND stato = 'completato' AND testo IS NOT NULL"


def _uuid_validi(valori: list) -> list[UUID]:
    return [u for v in valori if (u := _uuid(v))]


def testi_di(pool: ConnectionPool, utente: dict) -> list[dict]:
    with pool.connection() as c:
        return c.execute(f"SELECT {_CAMPI_TESTO}, l.riassunto IS NOT NULL AS ha_riassunto, "
                         "CASE WHEN l.chat <> 'ferma' THEN l.stato END AS lavorazione "
                         "FROM job j LEFT JOIN lavorazioni l ON l.job_id = j.id "
                         "WHERE j.proprietario_id = %s AND j.stato = 'completato' "
                         "AND j.testo IS NOT NULL ORDER BY j.creato_il DESC", (utente["id"],)).fetchall()


def _senza_accenti(sql: str) -> str:
    """Come la colonna testo_cercabile (migrazione 004): minuscole, vocali senza accento."""
    return (f"translate(lower({sql}), 'àáâäèéêëìíîïòóôöùúûüÀÁÂÄÈÉÊËÌÍÎÏÒÓÔÖÙÚÛÜ', "
            "'aaaaeeeeiiiioooouuuuaaaaeeeeiiiioooouuuu')")


def cerca_testi(pool: ConnectionPool, utente: dict, parole: str) -> list[dict]:
    """I testi con quelle parole nel titolo o dentro; se sono dentro, anche il pezzo intorno (senza i tempi)."""
    cercate = _senza_accenti("%(parole)s")
    with pool.connection() as c:
        righe = c.execute(
            "SELECT j.id, t.punto, CASE WHEN t.punto > 0 "
            "THEN substring(j.testo_unito FROM greatest(1, t.punto - 60) FOR 180) END AS estratto "
            f"FROM job j CROSS JOIN LATERAL (SELECT position({cercate} IN j.testo_cercabile) AS punto) t "
            "WHERE j.proprietario_id = %(utente)s AND j.stato = 'completato' "
            f"AND (t.punto > 0 OR position({cercate} IN {_senza_accenti('j.titolo')}) > 0)",
            {"parole": parole, "utente": utente["id"]}).fetchall()
    return [{"id": r["id"], "estratto": r["estratto"] and _parole_intere(r["estratto"], r["punto"] > 61).strip()}
            for r in righe]


def estratto(unito: str, punto: int) -> str:
    """Come cerca_testi, ma su un testo che non è nel database. `punto` parte da 1."""
    return _parole_intere(unito[max(0, punto - 61):][:180], punto > 61).strip()


def _parole_intere(pezzo: str, tagliato_prima: bool) -> str:
    """Toglie le parole spezzate ai bordi, senza mai toccare quelle cercate, che iniziano dopo 60 caratteri."""
    tagliato_dopo = len(pezzo) == 180
    if tagliato_prima:
        prima, _, dopo = pezzo.partition(" ")
        pezzo = f"…{dopo if len(prima) < 60 else pezzo}"
    return f"{pezzo.rpartition(' ')[0] or pezzo}…" if tagliato_dopo else pezzo


def sposta_testi(pool: ConnectionPool, utente: dict, ids: list, progetto_id: int | None) -> list[dict]:
    """In un altro progetto dell'utente, o fuori da tutti (None)."""
    with pool.connection() as c, c.transaction():
        if not _progetto_suo(c, utente, progetto_id):
            return []
        return c.execute(f"UPDATE job SET progetto_id = %s WHERE {_MIEI} RETURNING id",
                         (progetto_id, _uuid_validi(ids), utente["id"])).fetchall()


def conserva_testi(pool: ConnectionPool, utente: dict, ids: list, giorni: int | None) -> list[dict]:
    """
    None = conservati, non scadono più. Altrimenti scadono tra `giorni` contati da adesso: i clic non si sommano,
    così un testo resta a lungo solo se qualcuno ha scelto di conservarlo.
    """
    with pool.connection() as c:
        return c.execute(f"UPDATE job SET testo_scade_il = now() + make_interval(days => %s) WHERE {_MIEI} "
                         "RETURNING id, testo_scade_il", (giorni, _uuid_validi(ids), utente["id"])).fetchall()


def elimina_testi(pool: ConnectionPool, utente: dict, ids: list) -> list[dict]:
    with pool.connection() as c:
        return c.execute(f"DELETE FROM job WHERE {_MIEI} RETURNING id", (_uuid_validi(ids), utente["id"])).fetchall()


def titoli_di(pool: ConnectionPool, utente: dict, ids: list) -> list[dict]:
    """Per lo .zip: prima i nomi, poi i testi si leggono uno alla volta con job_con_testo."""
    with pool.connection() as c:
        return c.execute(f"SELECT id, titolo, creato_il FROM job WHERE {_MIEI} ORDER BY creato_il DESC",
                         (_uuid_validi(ids), utente["id"])).fetchall()


# --- testi sul drive (drive.py) ------------------------------------------------
# Le funzioni con `c` lavorano dentro la transazione che tiene il lucchetto: pagina e worker una alla volta.

def blocca_drive(c):
    c.execute("SELECT pg_advisory_xact_lock(hashtext('trascrivo:drive'))")


def progetti_in(c, utente: dict) -> list[dict]:
    return c.execute("SELECT id, nome FROM progetti WHERE proprietario_id = %s ORDER BY id", (utente["id"],)).fetchall()


def progetto_in(c, utente: dict, nome: str) -> int:
    """Per una cartella creata dal drive."""
    return c.execute("INSERT INTO progetti (proprietario_id, nome) VALUES (%s, %s) ON CONFLICT (proprietario_id, nome) "
                     "DO UPDATE SET nome = EXCLUDED.nome RETURNING id", (utente["id"], nome)).fetchone()["id"]


_CAMPI_DRIVE = "id, progetto_id, creato_il, durata_s, lingua, drive_percorso, drive_id, drive_parole AS parole"


def righe_drive(c, utente: dict) -> list[dict]:
    return c.execute(f"SELECT {_CAMPI_DRIVE} FROM job WHERE proprietario_id = %s AND drive_percorso IS NOT NULL",
                     (utente["id"],)).fetchall()


def togli_riga_drive(c, job_id: UUID):
    c.execute("DELETE FROM job WHERE id = %s AND drive_percorso IS NOT NULL", (job_id,))


def segna_riga_drive(c, utente: dict, riga: dict | None, percorso: str, file_id: str, progetto_id: int | None,
                     parole: int | None, quando: dt.datetime | None) -> dict:
    """La riga di un file. None = messo a mano sul drive: niente modello, quindi non conta tra le trascrizioni."""
    if riga is None:
        nuova = c.execute("INSERT INTO job (proprietario_id, progetto_id, stato, lingua, modello, creato_il, "
                          "drive_percorso, drive_id, drive_parole) VALUES (%s, %s, 'completato', '', '', %s, %s, %s, "
                          f"%s) RETURNING {_CAMPI_DRIVE}",
                          (utente["id"], progetto_id, quando, percorso, file_id, parole)).fetchone()
        da_riassumere(c, nuova["id"])
        return nuova
    parole = riga["parole"] if parole is None else parole
    prima = (riga["drive_percorso"], riga["drive_id"], riga["progetto_id"], riga["parole"])
    if (percorso, file_id, progetto_id, parole) == prima:
        return riga
    return c.execute("UPDATE job SET drive_percorso = %s, drive_id = %s, progetto_id = %s, drive_parole = %s "
                     f"WHERE id = %s AND proprietario_id = %s RETURNING {_CAMPI_DRIVE}",
                     (percorso, file_id, progetto_id, parole, riga["id"], utente["id"])).fetchone()


def cartella_rinominata(c, utente: dict, prima: str, dopo: str):
    c.execute("UPDATE job SET drive_percorso = %s || substr(drive_percorso, %s) WHERE proprietario_id = %s "
              "AND starts_with(drive_percorso, %s)", (dopo, len(prima) + 1, utente["id"], f"{prima}/"))
    c.execute("UPDATE lavorazioni l SET riassunto = %s || substr(riassunto, %s) FROM job j WHERE j.id = l.job_id "
              "AND j.proprietario_id = %s AND starts_with(riassunto, %s)",
              (dopo, len(prima) + 1, utente["id"], f"{prima}/"))


def prossimo_per_drive(pool: ConnectionPool, email: str) -> dict | None:
    """Un testo finito che è ancora qui. Finché aspetta il drive non scade."""
    with pool.connection() as c:
        return c.execute("UPDATE job SET testo_scade_il = NULL FROM (SELECT j.id, p.nome AS progetto FROM job j "
                         "JOIN utenti u ON u.id = j.proprietario_id LEFT JOIN progetti p ON p.id = j.progetto_id "
                         "WHERE u.email = %s AND j.stato = 'completato' AND j.testo <> '' "
                         "ORDER BY j.creato_il LIMIT 1) t WHERE job.id = t.id "
                         "RETURNING job.id, proprietario_id, titolo, testo, creato_il, progetto_id, progetto",
                         (email,)).fetchone()


def passa_al_drive(c, utente: dict, job: dict, percorso: str, file_id: str, parole: int) -> bool:
    """Da qui il testo e il titolo stanno solo nel file. False se nel frattempo sono cambiati."""
    c.execute("DELETE FROM job WHERE proprietario_id = %s AND drive_percorso = %s", (utente["id"], percorso))
    fatto = c.execute("UPDATE job SET testo = NULL, segmenti = NULL, titolo = '', drive_percorso = %s, drive_id = %s, "
                      "drive_parole = %s WHERE id = %s AND testo = %s AND titolo = %s "
                      "AND progetto_id IS NOT DISTINCT FROM %s",
                      (percorso, file_id, parole, job["id"], job["testo"], job["titolo"], job["progetto_id"]))
    if fatto.rowcount != 1:
        return False
    da_riassumere(c, job["id"])
    return True


# --- riassunti e chat con Claude (agente.py) --------------------------------------

def _sveglia_agente(c):
    c.execute("SELECT pg_notify(%s, '')", (CANALE_AGENTE,))


def da_riassumere(c, job_id: UUID):
    c.execute("INSERT INTO lavorazioni (job_id) VALUES (%s) ON CONFLICT DO NOTHING", (job_id,))
    _sveglia_agente(c)


def lavorazioni_in(c, utente: dict) -> dict[UUID, dict]:
    return {r["job_id"]: r for r in c.execute(
        "SELECT l.job_id, l.stato, l.riassunto, l.riassunto_id FROM lavorazioni l JOIN job j ON j.id = l.job_id "
        "WHERE j.proprietario_id = %s", (utente["id"],)).fetchall()}


def segna_riassunto(c, job_id: UUID, percorso: str | None, file_id: str | None):
    """Dove sta il riassunto. Con un file c'è, quindi è fatto: anche se l'ha messo lì una persona."""
    c.execute("INSERT INTO lavorazioni (job_id, stato, riassunto, riassunto_id) VALUES (%s, 'fatto', %s, %s) "
              "ON CONFLICT (job_id) DO UPDATE SET riassunto = EXCLUDED.riassunto, "
              "riassunto_id = EXCLUDED.riassunto_id, "
              "stato = CASE WHEN EXCLUDED.riassunto IS NULL THEN lavorazioni.stato ELSE 'fatto' END",
              (job_id, percorso, file_id))


def riprendi_lavorazioni(pool: ConnectionPool):
    """All'avvio dell'agente: quello rimasto a metà si rifà."""
    with pool.connection() as c, c.transaction():
        c.execute("UPDATE lavorazioni SET stato = 'da_fare' WHERE stato = 'in_corso'")
        c.execute("UPDATE lavorazioni SET chat = 'attesa' WHERE chat = 'in_corso'")


_SUE = ("SELECT l.job_id FROM lavorazioni l JOIN job j ON j.id = l.job_id JOIN utenti u ON u.id = j.proprietario_id "
        "WHERE (u.email = %s OR u.lavoro) AND u.attivo ")


def proprietario(pool: ConnectionPool, job_id: UUID) -> dict | None:
    with pool.connection() as c:
        return c.execute("SELECT u.* FROM utenti u JOIN job j ON j.proprietario_id = u.id WHERE j.id = %s",
                         (job_id,)).fetchone()


def riassunto_qui(pool: ConnectionPool, utente: dict, job_id) -> dict | None:
    """Un testo che sta nel database con il suo riassunto, «» se non c'è."""
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c:
        return c.execute("SELECT j.id, j.titolo, l.riassunto, l.riassunto_id, coalesce(l.testo_riassunto, '') AS "
                         "testo_riassunto, CASE WHEN l.stato = 'da_fare' AND l.chat = 'ferma' THEN 'errore' "
                         "ELSE l.stato END AS lavorazione FROM job j LEFT JOIN lavorazioni l ON l.job_id = j.id "
                         "WHERE j.id = %s AND j.proprietario_id = %s AND j.testo IS NOT NULL",
                         (uid, utente["id"])).fetchone()


def scrivi_riassunto_qui(pool: ConnectionPool, utente: dict, job_id, testo: str, nuovo_id: str,
                         da_id: str | None) -> bool:
    with pool.connection() as c:
        return c.execute("UPDATE lavorazioni l SET riassunto = 'database', riassunto_id = %s, testo_riassunto = %s "
                         "FROM job j WHERE j.id = l.job_id AND l.job_id = %s AND j.proprietario_id = %s "
                         "AND l.riassunto_id IS NOT DISTINCT FROM %s",
                         (nuovo_id, testo, job_id, utente["id"], da_id)).rowcount == 1


def prendi_riassunto(pool: ConnectionPool, email: str, al_giorno: int) -> dict | None:
    """Il prossimo da riassumere. Chi ha aperto la chat passa davanti, e non lo ferma il limite al giorno."""
    with pool.connection() as c:
        return c.execute(
            f"UPDATE lavorazioni SET stato = 'in_corso' WHERE job_id = ({_SUE} AND l.stato = 'da_fare' "
            "AND (j.drive_percorso IS NOT NULL OR u.lavoro AND j.testo IS NOT NULL) "
            "AND (l.chat = 'attesa' OR NOT u.lavoro AND l.riprova_dal <= now() "
            "AND (SELECT count(*) FROM lavorazioni f JOIN job k ON k.id = f.job_id WHERE k.proprietario_id = u.id "
            "     AND f.fatta_il > now() - interval '1 day') < %s) "
            "ORDER BY (l.chat = 'attesa') DESC, j.creato_il LIMIT 1 FOR UPDATE OF l SKIP LOCKED) "
            "RETURNING job_id, tentativi, chat = 'attesa' AS chiesto", (email, al_giorno)).fetchone()


def riassunto_concluso(pool: ConnectionPool, job_id: UUID, stato: str, errore: str = ""):
    """fatto, saltato o errore. Se non c'è un riassunto la chat che lo aspettava si ferma, e dice perché."""
    with pool.connection() as c, c.transaction():
        c.execute("UPDATE lavorazioni SET stato = %s, tentativi = 0, fatta_il = CASE WHEN %s = 'fatto' THEN now() "
                  "ELSE fatta_il END WHERE job_id = %s", (stato, stato, job_id))
        if errore:
            c.execute("UPDATE lavorazioni SET chat = 'ferma', chat_errore = %s WHERE job_id = %s AND chat = 'attesa'",
                      (errore, job_id))
        _sveglia_agente(c)


def riassunto_rimandato(pool: ConnectionPool, job_id: UUID, minuti: int, conta: bool, errore: str):
    with pool.connection() as c:
        c.execute("UPDATE lavorazioni SET stato = 'da_fare', tentativi = tentativi + %s, "
                  "riprova_dal = now() + make_interval(mins => %s), "
                  "chat_errore = CASE WHEN chat = 'attesa' THEN %s ELSE chat_errore END, chat = 'ferma' "
                  "WHERE job_id = %s",
                  (int(conta), minuti, errore, job_id))


def prendi_chat(pool: ConnectionPool, email: str) -> dict | None:
    with pool.connection() as c:
        return c.execute(
            f"UPDATE lavorazioni SET chat = 'in_corso' WHERE job_id = ({_SUE} AND l.chat = 'attesa' "
            "AND l.riassunto IS NOT NULL AND l.stato NOT IN ('da_fare', 'in_corso') "
            "LIMIT 1 FOR UPDATE OF l SKIP LOCKED) "
            "RETURNING job_id", (email,)).fetchone()


def chat_risposta(pool: ConnectionPool, job_id: UUID, testo: str = "", errore: str | None = None):
    with pool.connection() as c, c.transaction():
        fatto = c.execute("UPDATE lavorazioni SET chat = 'ferma', chat_errore = %s WHERE job_id = %s", (errore, job_id))
        if testo and fatto.rowcount:                     # il testo può essere stato eliminato nel frattempo
            c.execute("INSERT INTO chat_testi (job_id, chi, testo) VALUES (%s, 'claude', %s)", (job_id, testo))


def messaggi(pool: ConnectionPool, job_id: UUID) -> list[dict]:
    with pool.connection() as c:
        return c.execute("SELECT id, chi, testo FROM chat_testi WHERE job_id = %s ORDER BY id", (job_id,)).fetchall()


def chat_di(pool: ConnectionPool, utente: dict, job_id) -> dict | None:
    """La chat la legge solo il proprietario, come il testo."""
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c:
        r = c.execute("SELECT coalesce(l.stato, 'da_fare') AS stato, coalesce(l.chat, 'ferma') AS chat, l.chat_errore "
                      "AS errore, l.riassunto_id FROM job j LEFT JOIN lavorazioni l ON l.job_id = j.id WHERE j.id = %s "
                      "AND j.proprietario_id = %s AND (j.drive_percorso IS NOT NULL OR %s AND j.testo IS NOT NULL)",
                      (uid, utente["id"], utente["lavoro"])).fetchone()
    if r is None:
        return None
    detti = messaggi(pool, uid)
    return {**r, "messaggi": detti, "finita": utente["lavoro"] and _giro_fatto(detti)}


def _giro_fatto(detti: list[dict]) -> bool:
    """Claude ha chiesto, la persona ha risposto e lui ha corretto."""
    return bool(detti) and detti[-1]["chi"] == "claude" and any(m["chi"] == "utente" for m in detti)


def _un_giro_solo(detti: list[dict], testo: str):
    """Account «lavoro»: ogni testo si perfeziona una volta. Senza testo si può solo cominciare o riprovare."""
    if any(m["chi"] == "utente" for m in detti) if testo else bool(detti) and detti[-1]["chi"] == "claude":
        raise Limite("Il testo è già stato perfezionato: con questo account l'operazione è consentita una sola volta.")


def chat_scrivi(pool: ConnectionPool, utente: dict, job_id, testo: str) -> bool | None:
    """
    Tocca a Claude: con un messaggio, o senza per cominciare o riprovare. None se il testo non è suo, False se sta già
    rispondendo. Se il riassunto non c'è, prima si fa quello.
    """
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c, c.transaction():
        if not c.execute("SELECT 1 FROM job WHERE id = %s AND proprietario_id = %s "
                         "AND (drive_percorso IS NOT NULL OR %s AND testo IS NOT NULL) FOR UPDATE",
                         (uid, utente["id"], utente["lavoro"])).fetchone():
            return None
        if utente["lavoro"]:
            _un_giro_solo(c.execute("SELECT chi FROM chat_testi WHERE job_id = %s ORDER BY id", (uid,)).fetchall(),
                          testo)
        c.execute("INSERT INTO lavorazioni (job_id) VALUES (%s) ON CONFLICT DO NOTHING", (uid,))
        if not c.execute("UPDATE lavorazioni SET chat = 'attesa', chat_errore = NULL, stato = CASE "
                         "WHEN riassunto IS NULL AND stato <> 'in_corso' THEN 'da_fare' ELSE stato END "
                         "WHERE job_id = %s AND chat = 'ferma'", (uid,)).rowcount:
            return False
        if testo:
            c.execute("INSERT INTO chat_testi (job_id, chi, testo) VALUES (%s, 'utente', %s)", (uid, testo))
        _sveglia_agente(c)
    return True


# --- job: lato worker -------------------------------------------------------

def rimetti_in_coda_interrotti(pool: ConnectionPool) -> int:
    """All'avvio del worker: i job rimasti a metà (riavvio, crash) tornano in coda e riprenderanno."""
    with pool.connection() as c:
        return c.execute("UPDATE job SET stato = 'in_coda' WHERE stato = 'in_elaborazione'").rowcount


def prendi_prossimo(pool: ConnectionPool, automatico: str = "") -> dict | None:
    """Il prossimo job: prima per priorità, poi per ordine di arrivo. SKIP LOCKED: mai due worker sullo stesso.

    `glossari` è quello del progetto. Senza progetto, per l'utente con l'email `automatico` sono quelli di tutti i
    suoi: l'argomento lo si saprà solo dopo.
    """
    with pool.connection() as c:
        return c.execute(
            "UPDATE job j SET stato = 'in_elaborazione', iniziato_il = coalesce(j.iniziato_il, now()) "
            "FROM (SELECT id FROM job WHERE stato = 'in_coda' ORDER BY priorita DESC, creato_il "
            "      LIMIT 1 FOR UPDATE SKIP LOCKED) prossimo "
            "WHERE j.id = prossimo.id "
            "RETURNING j.id, j.lingua, j.modello, j.durata_s, j.avanzamento_s, "
            "ARRAY(SELECT p.glossario FROM progetti p WHERE p.glossario <> '' AND (p.id = j.progetto_id OR "
            "      (j.progetto_id IS NULL AND p.proprietario_id = j.proprietario_id AND p.proprietario_id = "
            "       (SELECT id FROM utenti WHERE email = %s))) ORDER BY p.id) AS glossari", (automatico,)).fetchone()


def segmenti_salvati(pool: ConnectionPool, job_id: UUID) -> list[tuple[float, float, str]]:
    """Segmenti confermati di un job ripreso dopo un'interruzione, in ordine."""
    with pool.connection() as c:
        righe = c.execute("SELECT inizio, fine, testo FROM job_segmenti WHERE job_id = %s ORDER BY inizio",
                          (job_id,)).fetchall()
    return [(r["inizio"], r["fine"], r["testo"]) for r in righe]


def salva_checkpoint(pool: ConnectionPool, job_id: UUID, nuovi: list[tuple[float, float, str]],
                     secondi: float) -> bool:
    """Segmenti nuovi e punto raggiunto, insieme. False se il job è stato annullato o eliminato."""
    with pool.connection() as c, c.transaction():
        if c.execute("UPDATE job SET avanzamento_s = %s WHERE id = %s AND stato = 'in_elaborazione'",
                     (secondi, job_id)).rowcount != 1:
            return False
        with c.cursor() as cur:
            cur.executemany("INSERT INTO job_segmenti (job_id, inizio, fine, testo) VALUES (%s, %s, %s, %s) "
                            "ON CONFLICT DO NOTHING", [(job_id, a, b, t) for a, b, t in nuovi])
    return True


def imposta_durata(pool: ConnectionPool, job_id: UUID, durata_s: float):
    with pool.connection() as c:
        c.execute("UPDATE job SET durata_s = %s WHERE id = %s", (durata_s, job_id))


def completa(pool: ConnectionPool, job_id: UUID, testo: str, segmenti: list, giorni_conservazione: int) -> bool:
    """
    Salva il testo finale e toglie i segmenti di lavoro. False se il job è stato annullato nel frattempo.
    Negli account «lavoro» scade dopo un giorno, qualunque sia la conservazione degli altri.
    """
    with pool.connection() as c, c.transaction():
        c.execute("DELETE FROM job_segmenti WHERE job_id = %s", (job_id,))
        return c.execute("UPDATE job SET stato = 'completato', finito_il = now(), testo = %s, segmenti = %s, "
                         "avanzamento_s = coalesce(durata_s, avanzamento_s), "
                         "testo_scade_il = now() + make_interval(days => CASE WHEN "
                         "(SELECT lavoro FROM utenti WHERE id = proprietario_id) THEN 1 ELSE %s END) "
                         "WHERE id = %s AND stato = 'in_elaborazione'",
                         (testo, Jsonb(segmenti), giorni_conservazione, job_id)).rowcount == 1


def scarta_segmenti(pool: ConnectionPool, job_id: UUID):
    """Job concluso senza testo (errore, annullato): i segmenti parziali non servono più."""
    with pool.connection() as c:
        c.execute("DELETE FROM job_segmenti WHERE job_id = %s", (job_id,))


def fallisci(pool: ConnectionPool, job_id: UUID, errore: str) -> bool:
    with pool.connection() as c:
        return c.execute("UPDATE job SET stato = 'errore', finito_il = now(), errore = %s "
                         "WHERE id = %s AND stato = 'in_elaborazione'", (errore[:300], job_id)).rowcount == 1


def stato_job(pool: ConnectionPool, job_id: UUID) -> str | None:
    with pool.connection() as c:
        riga = c.execute("SELECT stato FROM job WHERE id = %s", (job_id,)).fetchone()
    return riga["stato"] if riga else None


# --- rate limiting dell'accesso ---------------------------------------------

def tentativi_recenti(pool: ConnectionPool, chiave: str, minuti: int) -> int:
    with pool.connection() as c:
        return c.execute("SELECT count(*) AS n FROM tentativi_accesso WHERE chiave = %s "
                         "AND istante > now() - make_interval(mins => %s)", (chiave, minuti)).fetchone()["n"]


def registra_tentativo(pool: ConnectionPool, *chiavi: str):
    with pool.connection() as c, c.transaction():
        c.execute("DELETE FROM tentativi_accesso WHERE istante < now() - interval '1 day'")
        with c.cursor() as cur:
            cur.executemany("INSERT INTO tentativi_accesso (chiave) VALUES (%s)", [(k,) for k in chiavi])


def azzera_tentativi(pool: ConnectionPool, chiave: str):
    with pool.connection() as c:
        c.execute("DELETE FROM tentativi_accesso WHERE chiave = %s", (chiave,))


# --- inviti -----------------------------------------------------------------

def crea_invito(pool: ConnectionPool, admin: dict, id_hash: str, email: str, ruolo: str, giorni: int,
                lavoro: bool = False) -> dict:
    with pool.connection() as c:
        return c.execute("INSERT INTO inviti (id, email, ruolo, creato_da, scade_il, lavoro) "
                         "VALUES (%s, lower(%s), %s, %s, now() + make_interval(days => %s), %s) "
                         "RETURNING email, ruolo, scade_il, lavoro",
                         (id_hash, email.strip(), ruolo, admin["id"], giorni, lavoro)
                         ).fetchone()


def invito_valido(pool: ConnectionPool, id_hash: str) -> dict | None:
    with pool.connection() as c:
        return c.execute("SELECT email, ruolo, scade_il FROM inviti WHERE id = %s AND usato_il IS NULL "
                         "AND scade_il > now()", (id_hash,)).fetchone()


def usa_invito(pool: ConnectionPool, id_hash: str, nome: str, hash_password: str, termini: str) -> dict | None:
    """Crea l'utente e consuma l'invito, tutto o niente. None se l'invito non vale o l'email esiste già."""
    with pool.connection() as c, c.transaction():
        invito = c.execute("SELECT email, ruolo, lavoro FROM inviti WHERE id = %s AND usato_il IS NULL "
                           "AND scade_il > now() FOR UPDATE", (id_hash,)).fetchone()
        if invito is None or c.execute("SELECT 1 FROM utenti WHERE email = %s", (invito["email"],)).fetchone():
            return None
        c.execute("UPDATE inviti SET usato_il = now() WHERE id = %s", (id_hash,))
        return c.execute("INSERT INTO utenti (email, nome, hash_password, ruolo, lavoro, termini, termini_il) "
                         "VALUES (%s, %s, %s, %s, %s, %s, now()) "
                         "RETURNING id, email",
                         (invito["email"], nome, hash_password, invito["ruolo"], invito["lavoro"], termini)
                         ).fetchone()


def inviti_in_attesa(pool: ConnectionPool) -> list[dict]:
    with pool.connection() as c:
        return c.execute("SELECT left(id, 12) AS id, email, ruolo, lavoro, creato_il, scade_il FROM inviti "
                         "WHERE usato_il IS NULL AND scade_il > now() ORDER BY creato_il DESC").fetchall()


def revoca_invito(pool: ConnectionPool, prefisso: str) -> bool:
    with pool.connection() as c:
        return c.execute("DELETE FROM inviti WHERE left(id, 12) = %s AND usato_il IS NULL",
                         (prefisso,)).rowcount == 1


# --- amministrazione: utenti e coda -----------------------------------------

def elenco_utenti(pool: ConnectionPool) -> list[dict]:
    """Gli utenti e quanto usano il servizio: solo conti, mai titoli o testi."""
    with pool.connection() as c:
        return c.execute(
            "SELECT u.id, u.email, u.nome, u.ruolo, u.lavoro, u.attivo, u.max_mb, u.max_minuti, u.max_job_giorno, "
            "u.creato_il, u.termini_il, u.ultimo_uso, k.*, j.* FROM utenti u "
            "CROSS JOIN LATERAL (SELECT coalesce(sum(file), 0)::int AS file_totali, "
            "  coalesce(sum(secondi), 0) AS secondi_totali, "
            "  coalesce(sum(file) FILTER (WHERE giorno > current_date - 30), 0)::int AS file_mese, "
            "  coalesce(sum(secondi) FILTER (WHERE giorno > current_date - 30), 0) AS secondi_mese "
            "  FROM consumi WHERE utente_id = u.id) k "
            "CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE modello <> '' AND creato_il > now() - interval '1 day') "
            "  AS job_oggi, "
            "  count(*) FILTER (WHERE stato = 'completato') AS testi, "
            "  coalesce(sum(dimensione), 0)::bigint AS spazio FROM job WHERE proprietario_id = u.id) j "
            "ORDER BY u.creato_il").fetchall()


def aggiorna_utente(pool: ConnectionPool, admin: dict, utente_id: int, attivo: bool,
                    max_mb: int | None, max_minuti: int | None, max_job_giorno: int | None) -> dict | None:
    """Disattiva o riattiva e imposta i limiti. Un admin non può disattivare sé stesso."""
    if utente_id == admin["id"] and not attivo:
        return None
    with pool.connection() as c, c.transaction():
        riga = c.execute("UPDATE utenti SET attivo = %s, max_mb = %s, max_minuti = %s, max_job_giorno = %s "
                         "WHERE id = %s RETURNING id", (attivo, max_mb, max_minuti, max_job_giorno, utente_id)
                         ).fetchone()
        if riga and not attivo:      # disattivato: fuori subito da tutte le sessioni
            c.execute("DELETE FROM sessioni WHERE utente_id = %s", (utente_id,))
        return riga


def elimina_utente(pool: ConnectionPool, admin: dict, utente_id: int) -> list[UUID] | None:
    """
    L'account e tutto quello che ha nel database: testi, riassunti, chat, progetti, conti, sessioni, inviti. Restituisce
    gli ID dei job, per togliere gli audio rimasti. None se non c'è, o se è chi lo chiede.
    """
    with pool.connection() as c, c.transaction():
        utente = c.execute("SELECT email FROM utenti WHERE id = %s AND id <> %s FOR UPDATE",
                           (utente_id, admin["id"])).fetchone()
        if utente is None:
            return None
        ids = [r["id"] for r in c.execute("DELETE FROM job WHERE proprietario_id = %s RETURNING id",
                                          (utente_id,)).fetchall()]
        c.execute("DELETE FROM inviti WHERE email = %s", (utente["email"],))
        c.execute("DELETE FROM utenti WHERE id = %s", (utente_id,))
        return ids


def coda_admin(pool: ConnectionPool) -> list[dict]:
    """Job attivi e delle ultime 24 ore di tutti gli utenti: solo metadati, mai titoli, testi o progetti."""
    with pool.connection() as c:
        return c.execute(
            f"SELECT {_CAMPI_JOB}, u.email AS proprietario FROM job j JOIN utenti u ON u.id = j.proprietario_id "
            "WHERE j.stato IN ('in_coda', 'in_elaborazione') "
            "OR j.creato_il > now() - interval '1 day' "
            "ORDER BY (j.stato = 'in_elaborazione') DESC, (j.stato = 'in_coda') DESC, "
            "j.priorita DESC, j.creato_il LIMIT 300").fetchall()


def imposta_priorita(pool: ConnectionPool, job_id, priorita: int) -> dict | None:
    uid = _uuid(job_id)
    if uid is None:
        return None
    with pool.connection() as c:
        return c.execute("UPDATE job SET priorita = %s WHERE id = %s AND stato = 'in_coda' RETURNING id",
                         (priorita, uid)).fetchone()


# --- conservazione ----------------------------------------------------------

def pulizia(pool: ConnectionPool, giorni_conservazione: int) -> dict:
    """
    Cancella quello che non serve più: job completati col testo scaduto (riga e testo), job in errore o
    annullati più vecchi della conservazione, sessioni e inviti scaduti, tentativi di accesso vecchi.
    I testi conservati non hanno scadenza (testo_scade_il NULL) e restano.
    """
    with pool.connection() as c, c.transaction():
        conti = {
            "job_scaduti": c.execute("DELETE FROM job WHERE stato = 'completato' AND testo_scade_il < now()"
                                     ).rowcount,
            "job_chiusi": c.execute("DELETE FROM job WHERE stato IN ('errore', 'annullato') "
                                    "AND finito_il < now() - make_interval(days => CASE WHEN (SELECT lavoro "
                                    "FROM utenti WHERE id = proprietario_id) THEN 1 ELSE %s END)",
                                    (giorni_conservazione,)).rowcount,
            "sessioni": c.execute("DELETE FROM sessioni WHERE scade_il < now()").rowcount,
            "inviti": c.execute("DELETE FROM inviti WHERE scade_il < now() "
                                "OR usato_il < now() - interval '1 day'").rowcount,
            "tentativi": c.execute("DELETE FROM tentativi_accesso WHERE istante < now() - interval '1 day'"
                                   ).rowcount,
        }
    return conti


def job_attivi(pool: ConnectionPool) -> set[str]:
    """ID dei job ancora in coda o in elaborazione: i loro file audio non si toccano."""
    with pool.connection() as c:
        return {str(r["id"]) for r in c.execute(
            "SELECT id FROM job WHERE stato IN ('in_coda', 'in_elaborazione')").fetchall()}
