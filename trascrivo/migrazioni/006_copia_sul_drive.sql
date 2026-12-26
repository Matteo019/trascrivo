-- Copia dei testi di un utente su Seafile (trascrivo/drive.py).
-- drive_percorso: dove sta la copia, dentro la libreria. drive_aggiornare: testo, titolo o progetto cambiati.
ALTER TABLE job ADD COLUMN drive_percorso TEXT;
ALTER TABLE job ADD COLUMN drive_aggiornare BOOLEAN NOT NULL DEFAULT TRUE;
