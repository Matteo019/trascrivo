"""
Trascrizione di un file audio con checkpoint.

L'audio passa a faster-whisper con il VAD attivo (salta i silenzi), a blocchi di 5 minuti tagliati nelle
pause: così la RAM non cresce con la durata del file. I segmenti vengono scritti
man mano nel database insieme al punto raggiunto, così un job interrotto (riavvio, crash, errore)
riparte da lì e non dall'inizio.
"""

import gc
import logging
import re
import time
from collections.abc import Callable, Iterator
from itertools import zip_longest
from typing import Protocol

import numpy as np

from .audio import FREQUENZA

log = logging.getLogger(__name__)

# Frasi che Whisper «inventa» sul silenzio o sul rumore (dall'app desktop)
INVENTATE = {
    "grazie.", "grazie", "grazie a tutti.", "grazie per la visione.",
    "sottotitoli creati dalla comunità amara.org", "sottotitoli a cura di qtss",
    "thank you.", "thank you", "thanks for watching.", "thank you for watching.", "you", "bye.",
    "subtitles by the amara.org community", "...", "",
}
GLOSSARIO_MAX_CARATTERI = 500     # Whisper usa al massimo ~224 token di prompt
PAUSA_PARAGRAFO_S = 2.0
PARAGRAFO_MAX_S = 60.0
CHECKPOINT_OGNI_S = 3.0          # abbastanza spesso per riprendere, senza martellare il database
# faster-whisper analizza in una volta tutto l'audio che riceve: ~60 MB di RAM per ogni minuto
BLOCCO_S = 300
CERCA_PAUSA_S = 30                # il taglio cade nel punto più silenzioso degli ultimi secondi del blocco
# si parte dalla lettura più probabile; se viene ripetitiva o poco sicura si riprova con un po' più di libertà
TEMPERATURE = (0.0, 0.2, 0.4, 0.6)
LINGUA_SICURA_S = 30              # parlato che basta per fidarsi della lingua riconosciuta (una finestra di Whisper)


def inventato(testo: str) -> bool:
    """Solo frasi inventate, anche ripetute (es. «Grazie a tutti. Grazie a tutti.»)."""
    # firme di sottotitolatori sul silenzio, es. «Grazie www.sito.com»: testo breve con un indirizzo web
    if len(testo) < 80 and re.search(r"(www\.|https?:|\.(com|it|org|net)\b)", testo.lower()):
        return True
    frasi = re.findall(r"[^.!?]+[.!?]*", testo.lower())
    return all(re.sub(r"[!?]+$", ".", f.strip()) in INVENTATE for f in frasi)


def elenco_termini(glossario: str) -> list[str]:
    """I termini di un glossario: uno per riga o separati da virgola, # = commento."""
    return [t.strip() for riga in glossario.splitlines() if not riga.strip().startswith("#")
            for t in riga.split(",") if t.strip()]


def termini_glossario(glossari: list[str]) -> str:
    """Termini (uno per riga o separati da virgola, # = commento) in una riga per Whisper, senza doppioni.

    Con più glossari se ne prende uno a testa per giro: se non ci stanno tutti, nessun progetto resta fuori.
    """
    scelti, lunghezza = {}, 0
    for termine in (t for giro in zip_longest(*map(elenco_termini, glossari)) for t in giro if t):
        if termine.casefold() in scelti:
            continue
        lunghezza += len(termine) + 2
        if lunghezza - 2 > GLOSSARIO_MAX_CARATTERI:
            break
        scelti[termine.casefold()] = termine
    return ", ".join(scelti.values())


def fine_blocco(audio: np.ndarray, inizio: int) -> int:
    """Campione in cui finisce il blocco che parte da `inizio`: in una pausa, per non tagliare le parole."""
    fine, cerca, finestra = inizio + BLOCCO_S * FREQUENZA, CERCA_PAUSA_S * FREQUENZA, FREQUENZA // 5
    if len(audio) <= fine + cerca:    # l'ultimo blocco può essere un po' più lungo: mai un avanzo di pochi secondi
        return len(audio)
    volume = np.square(audio[fine - cerca:fine], dtype=np.float32).reshape(-1, finestra).mean(axis=1)
    return fine - cerca + int(volume.argmin()) * finestra + finestra // 2


class Motore(Protocol):
    def segmenti(self, audio: np.ndarray, lingua: str | None,
                 glossari: list[str]) -> Iterator[tuple[float, float, str]]:
        """Segmenti (inizio_s, fine_s, testo) relativi all'audio passato (PCM 16 bit), generati man mano."""

    def scarica(self):
        """Libera la memoria: il modello si ricarica da solo al prossimo lavoro."""


class WhisperLocale:
    """faster-whisper int8 su CPU. Il modello si carica al primo job e resta finché c'è lavoro."""

    def __init__(self, nome_modello: str, thread: int, beam: int):
        self.nome_modello, self.thread, self.beam = nome_modello, thread, beam
        self._modello = None

    def carica(self):
        if self._modello is None:
            from faster_whisper import WhisperModel
            inizio = time.monotonic()
            parametri = {"device": "cpu", "compute_type": "int8", "cpu_threads": self.thread}
            try:
                # di norma il modello è già nel volume: nessuna connessione a Hugging Face
                self._modello = WhisperModel(self.nome_modello, local_files_only=True, **parametri)
            except Exception:  # noqa: BLE001 — primo avvio o modello cambiato: si scarica una volta sola
                log.info("modello %s non presente: lo scarico (una volta sola)", self.nome_modello)
                self._modello = WhisperModel(self.nome_modello, **parametri)
            log.info("modello %s caricato in %.1f s", self.nome_modello, time.monotonic() - inizio)
        return self._modello

    def scarica(self):
        """Fuori dalla memoria finché non serve: sono 1-2 GB, che al resto del server fanno comodo."""
        if self._modello is not None:
            self._modello = None
            gc.collect()
            log.info("modello tolto dalla memoria: niente da trascrivere")

    def segmenti(self, audio, lingua, glossari):
        termini = termini_glossario(glossari)
        inizio = 0
        while inizio < len(audio):
            fine, da = fine_blocco(audio, inizio), inizio / FREQUENZA
            blocco = np.array(audio[inizio:fine], dtype=np.float32) / 32768.0      # in [-1, 1], come vuole Whisper
            segmenti, info = self.carica().transcribe(
                blocco, language=lingua, beam_size=self.beam, temperature=TEMPERATURE,
                vad_filter=True, vad_parameters={"min_silence_duration_ms": 500},
                # niente testo precedente come contesto: evita i cicli di frasi ripetute;
                # il glossario va negli hotwords, che a differenza di initial_prompt valgono per ogni finestra
                condition_on_previous_text=False,
                hotwords=f"Termini: {termini}." if termini else None)
            for s in segmenti:        # generatore pigro: il lavoro avviene qui, segmento per segmento
                yield da + s.start, da + s.end, s.text.strip()
            # con «auto» la lingua è una sola per tutto il file: scegliendola a ogni blocco, Whisper a volte
            # prende per inglese un pezzo in italiano e lo traduce
            if lingua is None and info.duration_after_vad >= LINGUA_SICURA_S:
                lingua = info.language
            inizio = fine


class Annullato(Exception):
    pass


Segmento = tuple[float, float, str]


def trascrivi(motore: Motore, audio: np.ndarray, lingua: str, glossari: list[str], gia_fatti: list[Segmento],
              da_secondi: float, salva: Callable[[list[Segmento], float], bool]) -> list[Segmento]:
    """
    Trascrive da `da_secondi` in poi. `gia_fatti` sono i segmenti confermati delle esecuzioni precedenti.
    Ogni CHECKPOINT_OGNI_S chiama `salva(nuovi_segmenti, punto)`, che li registra insieme al punto raggiunto
    (in una sola transazione) e restituisce False se il job è stato annullato.
    Restituisce tutti i segmenti; quelli dopo l'ultimo checkpoint li salva chi chiama, con il testo finale.
    """
    segmenti = list(gia_fatti)
    da_salvare: list[Segmento] = []
    inizio_campione = int(da_secondi * FREQUENZA)
    ultimo_salvataggio = time.monotonic()
    precedente = segmenti[-1][2] if segmenti else ""
    for a, b, testo in motore.segmenti(audio[inizio_campione:], None if lingua == "auto" else lingua, glossari):
        a, b = round(float(a) + da_secondi, 2), round(float(b) + da_secondi, 2)
        if testo and not inventato(testo) and testo != precedente:   # niente cicli di frasi uguali
            segmenti.append((a, b, testo))
            da_salvare.append((a, b, testo))
            precedente = testo
        if time.monotonic() - ultimo_salvataggio >= CHECKPOINT_OGNI_S:
            if not salva(da_salvare, b):
                raise Annullato()
            da_salvare = []
            ultimo_salvataggio = time.monotonic()
    return segmenti


def ora(secondi: float) -> str:
    s = int(secondi)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def paragrafi(segmenti: list[Segmento]) -> list[list[Segmento]]:
    """Segmenti raggruppati in paragrafi: si va a capo nelle pause, o dopo un minuto."""
    gruppi: list[list[Segmento]] = []
    fine_prec = 0.0
    for s in segmenti:
        a, b, _ = s
        if not gruppi or a - fine_prec >= PAUSA_PARAGRAFO_S or a - gruppi[-1][0][0] >= PARAGRAFO_MAX_S:
            gruppi.append([])
        gruppi[-1].append(s)
        fine_prec = b
    return gruppi


def formatta(segmenti: list[Segmento]) -> str:
    """Testo finale: ogni paragrafo con l'ora d'inizio."""
    return "".join(f"[{ora(p[0][0])}] {' '.join(t for _, _, t in p)}\n\n" for p in paragrafi(segmenti))
