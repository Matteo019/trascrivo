-- Account «lavoro»: dati che non devono restare. Tutto si cancella dopo un giorno, niente drive, limiti stretti e Claude
-- solo a richiesta (trascrivo/lavoro.py). Si sceglie nell'invito.
ALTER TABLE utenti ADD COLUMN lavoro BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE inviti ADD COLUMN lavoro BOOLEAN NOT NULL DEFAULT FALSE;
-- il riassunto di chi non ha il drive: sparisce con la riga del suo testo
ALTER TABLE lavorazioni ADD COLUMN testo_riassunto TEXT;
