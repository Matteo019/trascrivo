-- Quale versione di «Privacy e termini» ha accettato l'utente, e quando (trascrivo/termini.py)
ALTER TABLE utenti ADD COLUMN termini TEXT;
ALTER TABLE utenti ADD COLUMN termini_il TIMESTAMPTZ;
