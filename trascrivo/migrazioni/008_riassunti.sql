-- I riassunti di chi ha i testi sul drive (trascrivo/agente.py). Il riassunto è un file accanto alla trascrizione: qui c'è
-- solo dove sta e a che punto è.
CREATE TABLE lavorazioni (
    job_id          UUID PRIMARY KEY REFERENCES job(id) ON DELETE CASCADE,
    stato           TEXT NOT NULL DEFAULT 'da_fare' CHECK (stato IN ('da_fare', 'in_corso', 'fatto', 'saltato', 'errore')),
    tentativi       INTEGER NOT NULL DEFAULT 0,
    riprova_dal     TIMESTAMPTZ NOT NULL DEFAULT now(),
    fatta_il        TIMESTAMPTZ,
    -- il file nella libreria e il suo contenuto, come drive_percorso e drive_id di job
    riassunto       TEXT,
    riassunto_id    TEXT,
    -- la chat per perfezionarlo: tocca a Claude quando è «attesa»
    chat            TEXT NOT NULL DEFAULT 'ferma' CHECK (chat IN ('ferma', 'attesa', 'in_corso')),
    chat_errore     TEXT
);

CREATE TABLE chat_testi (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id      UUID NOT NULL REFERENCES job(id) ON DELETE CASCADE,
    chi         TEXT NOT NULL CHECK (chi IN ('utente', 'claude')),
    testo       TEXT NOT NULL,
    creato_il   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX chat_testi_job ON chat_testi(job_id, id);

INSERT INTO lavorazioni (job_id) SELECT id FROM job WHERE drive_percorso IS NOT NULL;
