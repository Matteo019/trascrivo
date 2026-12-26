-- Raccolta dei testi: titolo, segmenti con i tempi, file .txt importati, conteggi e testo già pronto per la ricerca.

-- Proposto dal nome del file, lo cambia chi l'ha caricato. È un dato personale: mai nei log, sparisce con la riga.
ALTER TABLE job ADD COLUMN titolo TEXT NOT NULL DEFAULT '';

-- Segmenti del testo finale, [[inizio, fine, testo], ...]: servono per leggere e correggere nella pagina e per i
-- sottotitoli. NULL nei testi importati e in quelli più vecchi di questa migrazione: lì c'è solo job.testo.
ALTER TABLE job ADD COLUMN segmenti JSONB;

-- TRUE = .txt portato dall'utente, mai passato dalla coda: ha un suo limite al giorno.
ALTER TABLE job ADD COLUMN importato BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN job.testo_scade_il IS 'NULL in un job completato = testo conservato, la pulizia lo salta';

-- Colonne calcolate dal database, così l'elenco e la ricerca non rileggono ogni volta tutti i testi.
ALTER TABLE job
    -- i tempi a inizio riga non sono parole
    ADD COLUMN parole INTEGER GENERATED ALWAYS AS
        (regexp_count(testo, '\S+') - regexp_count(testo, '^\[\d+:\d\d:\d\d\]', 1, 'n')) STORED,
    ADD COLUMN dimensione INTEGER GENERATED ALWAYS AS (octet_length(testo)) STORED,
    -- tutto di fila, senza tempi né a capo: da qui il pezzo da mostrare nei risultati
    ADD COLUMN testo_unito TEXT GENERATED ALWAYS AS
        (regexp_replace(testo, '\s*\[\d+:\d\d:\d\d\]\s*|\s+', ' ', 'g')) STORED,
    -- lo stesso, lettera per lettera, ma minuscolo e senza accenti: cercando «perche» si trova «Perché»
    ADD COLUMN testo_cercabile TEXT GENERATED ALWAYS AS
        (translate(lower(regexp_replace(testo, '\s*\[\d+:\d\d:\d\d\]\s*|\s+', ' ', 'g')),
                   'àáâäèéêëìíîïòóôöùúûüÀÁÂÄÈÉÊËÌÍÎÏÒÓÔÖÙÚÛÜ', 'aaaaeeeeiiiioooouuuuaaaaeeeeiiiioooouuuu')) STORED;
