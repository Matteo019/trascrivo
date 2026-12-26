-- Utilizzi per utente e avvisi a pagina chiusa. Via l'importazione dei .txt.

-- Quanto usa il servizio ogni utente, giorno per giorno: i job spariscono con i testi, questi conti restano.
CREATE TABLE consumi (
    utente_id   BIGINT NOT NULL REFERENCES utenti(id) ON DELETE CASCADE,
    giorno      DATE NOT NULL,
    file        INTEGER NOT NULL DEFAULT 0,
    secondi     DOUBLE PRECISION NOT NULL DEFAULT 0,
    PRIMARY KEY (utente_id, giorno)
);
INSERT INTO consumi (utente_id, giorno, file, secondi)
    SELECT proprietario_id, creato_il::date, count(*), coalesce(sum(durata_s), 0)
    FROM job WHERE NOT importato GROUP BY 1, 2;

ALTER TABLE utenti ADD COLUMN ultimo_uso TIMESTAMPTZ;
UPDATE utenti u SET ultimo_uso = (SELECT max(creata_il) FROM sessioni WHERE utente_id = u.id);

ALTER TABLE job DROP COLUMN importato;

-- I dispositivi che vogliono un avviso a fine lavoro. Legati alla sessione: uscendo, o alla scadenza, spariscono.
CREATE TABLE avvisi (
    endpoint    TEXT PRIMARY KEY,
    sessione_id TEXT NOT NULL REFERENCES sessioni(id) ON DELETE CASCADE,
    sito        TEXT NOT NULL
);
CREATE INDEX avvisi_sessione ON avvisi(sessione_id);

-- Quello che il servizio si crea da solo, per esempio la chiave con cui firma gli avvisi.
CREATE TABLE impostazioni (
    nome    TEXT PRIMARY KEY,
    valore  TEXT NOT NULL
);
