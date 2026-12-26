-- I testi di chi usa il drive non si copiano più: stanno solo lì (trascrivo/drive.py). Qui di quei testi resta la riga
-- con durata, lingua e data, senza titolo né testo.
-- drive_percorso: il file nella libreria. drive_id: il suo contenuto, per ritrovarlo se dal drive cambia nome.
ALTER TABLE job ADD COLUMN drive_id TEXT;
ALTER TABLE job ADD COLUMN drive_parole INTEGER;
UPDATE job SET drive_percorso = NULL WHERE drive_aggiornare;
UPDATE job SET testo = NULL, segmenti = NULL, titolo = '', testo_scade_il = NULL WHERE drive_percorso IS NOT NULL;
ALTER TABLE job DROP COLUMN drive_aggiornare;
CREATE UNIQUE INDEX job_drive ON job(proprietario_id, drive_percorso) WHERE drive_percorso IS NOT NULL;
