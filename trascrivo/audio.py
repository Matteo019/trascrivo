"""
Controllo e conversione dei file audio con ffprobe/ffmpeg.
Il tipo si verifica sul contenuto (formato del contenitore), non sull'estensione.
"""

import json
import subprocess
from pathlib import Path

import numpy as np

FREQUENZA = 16000
# nomi dei contenitori secondo ffprobe: opus/ogg, mp3, wav, m4a, webm
FORMATI_AMMESSI = {"ogg", "mp3", "wav", "mov,mp4,m4a,3gp,3g2,mj2", "matroska,webm"}


class AudioNonValido(ValueError):
    pass


def analizza(percorso: Path) -> float:
    """Durata in secondi; AudioNonValido se non è un audio in un formato ammesso."""
    try:
        uscita = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(percorso)],
            capture_output=True, timeout=60, check=True).stdout
        info = json.loads(uscita)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        raise AudioNonValido("Il file non è un audio leggibile.") from None
    formato = info.get("format", {})
    if formato.get("format_name") not in FORMATI_AMMESSI:
        raise AudioNonValido("Formato non supportato. Formati ammessi: opus/ogg, mp3, wav, m4a e webm.")
    if not any(s.get("codec_type") == "audio" for s in info.get("streams", [])):
        raise AudioNonValido("Il file non contiene audio.")
    try:
        durata = float(formato.get("duration") or 0)
    except ValueError:
        durata = 0.0
    if durata <= 0:
        # i webm del browser spesso non hanno la durata nell'intestazione: la si legge in fondo al file
        durata = _durata_dai_pacchetti(percorso) or _durata_decodificando(percorso)
    if durata <= 0:
        raise AudioNonValido("Il file audio è vuoto.")
    return durata


def _durata_dai_pacchetti(percorso: Path) -> float:
    """L'ora dell'ultimo pacchetto, senza decodificare: anche con 8 ore di audio la risposta arriva in pochi secondi."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "packet=pts_time",
                            "-of", "csv=p=0", str(percorso)], capture_output=True, timeout=80, check=True)
    except subprocess.SubprocessError:
        return 0.0
    for riga in reversed(r.stdout[-2000:].split()[1:]):
        try:
            return float(riga.strip(b","))
        except ValueError:
            continue
    return 0.0


def _durata_decodificando(percorso: Path) -> float:
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(percorso), "-vn", "-ac", "1",
                            "-ar", "8000", "-f", "s16le", "-"], capture_output=True, timeout=600, check=True)
    except subprocess.SubprocessError:
        raise AudioNonValido("Il file non è un audio leggibile.") from None
    return len(r.stdout) / 2 / 8000


def converti(sorgente: Path, destinazione: Path, normalizza: bool):
    """Qualsiasi formato ammesso -> WAV PCM 16 bit, mono, 16 kHz (il formato che usa Whisper)."""
    # il nome definitivo solo a conversione finita: dopo un riavvio a metà non si scambia un pezzo per il file intero
    parziale = destinazione.with_suffix(".parziale")
    filtri = ["-af", "dynaudnorm=f=250:g=15"] if normalizza else []   # voce lontana dal microfono alzata
    comando = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(sorgente), "-vn", *filtri,
               "-ac", "1", "-ar", str(FREQUENZA), "-c:a", "pcm_s16le", "-f", "wav", str(parziale)]
    try:
        subprocess.run(comando, capture_output=True, timeout=4 * 3600, check=True)
        parziale.replace(destinazione)
    except subprocess.SubprocessError:
        parziale.unlink(missing_ok=True)
        raise AudioNonValido("Conversione dell'audio non riuscita.") from None


def leggi_wav(percorso: Path) -> np.ndarray:
    """WAV convertito -> campioni PCM 16 bit (16 kHz mono) mappati dal disco: in RAM entra solo ciò che si usa."""
    import wave
    with open(percorso, "rb") as f:
        wave.open(f)              # legge l'intestazione e si ferma dove iniziano i campioni
        inizio = f.tell()
    return np.memmap(percorso, dtype=np.int16, mode="r", offset=inizio)
