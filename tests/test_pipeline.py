import re
import struct
from types import SimpleNamespace

import numpy as np

from trascrivo import pipeline
from trascrivo.audio import FREQUENZA, leggi_wav


def test_frasi_inventate():
    assert pipeline.inventato("Grazie a tutti. Grazie a tutti.")
    assert pipeline.inventato("Sottotitoli a cura di QTSS")
    assert pipeline.inventato("Grazie www.sito.com")
    assert not pipeline.inventato("Grazie, passiamo al secondo teorema.")


def test_glossario():
    g = "# commento\nderivata, integrale\n\nlimite\n"
    assert pipeline.termini_glossario([g]) == "derivata, integrale, limite"
    assert pipeline.termini_glossario([]) == ""
    # più progetti: un termine a testa, senza doppioni, e mai una parola tagliata a metà
    assert pipeline.termini_glossario([g, "Panthera\nLimite, ODBC"]) == "derivata, Panthera, integrale, Limite, ODBC"
    lungo = pipeline.termini_glossario([", ".join(f"parola{i}" for i in range(500)), "ultima"])
    assert "ultima" in lungo and len(lungo) <= pipeline.GLOSSARIO_MAX_CARATTERI
    assert lungo.rsplit(", ", 1)[1] in {f"parola{i}" for i in range(500)}


def test_formatta_paragrafi():
    seg = [(0, 4, "Buongiorno."), (4.5, 8, "Oggi limiti."), (12, 15, "Nuovo argomento."), (3700, 3702, "Fine.")]
    testo = pipeline.formatta(seg)
    assert testo == ("[00:00:00] Buongiorno. Oggi limiti.\n\n[00:00:12] Nuovo argomento.\n\n"
                     "[01:01:40] Fine.\n\n")


def test_nessuna_dipendenza_esterna():
    """Né codice né dipendenze verso servizi esterni di trascrizione o AI. Claude solo dall'agente, per chi usa il drive."""
    from pathlib import Path
    radice = Path(__file__).resolve().parent.parent
    vietati = ("groq", "openai", "anthropic", "nvidia", "gemini", "mistral", "deepseek", "openrouter",
               "wikipedia", "speaches")
    requisiti = (radice / "requirements.txt").read_text().lower()
    codice = "\n".join(p.read_text(encoding="utf-8").lower()
                       for d in ("trascrivo", "web") for p in (radice / d).rglob("*")
                       if p.suffix in (".py", ".js", ".html") and p.name != "claude.py")
    chi_lo_usa = [p.name for p in (radice / "trascrivo").glob("*.py") if re.search(r"import .*\bclaude\b", p.read_text("utf-8"))]
    assert chi_lo_usa == ["agente.py"]
    for nome in vietati:
        assert nome not in requisiti, nome
        assert nome not in codice, nome


class ModelloFinto:
    """Al posto di faster-whisper: un segmento lungo quanto il blocco; ricorda blocchi e lingue ricevuti."""

    def __init__(self, riconosciute=()):
        self.riconosciute = list(riconosciute)     # (lingua, secondi di parlato) di ogni blocco
        self.blocchi, self.lingue = [], []

    def transcribe(self, audio, language, **_):
        assert audio.dtype == np.float32 and np.abs(audio).max() <= 1
        durata = len(audio) / FREQUENZA
        self.blocchi.append(durata)
        self.lingue.append(language)
        lingua, parlato = self.riconosciute.pop(0) if self.riconosciute else (language, durata)
        return (iter([SimpleNamespace(start=0.0, end=durata, text=f" blocco {len(self.blocchi)} ")]),
                SimpleNamespace(language=lingua, duration_after_vad=parlato))


def motore_finto(monkeypatch, **kw):
    monkeypatch.setattr(pipeline, "BLOCCO_S", 60)
    monkeypatch.setattr(pipeline, "CERCA_PAUSA_S", 10)
    motore = pipeline.WhisperLocale("finto", 1, 1)
    motore._modello = ModelloFinto(**kw)
    return motore, motore._modello


def rumore(secondi, *pause):
    """Rumore forte al posto della voce, silenzio nei tratti (da_s, a_s) indicati."""
    dati = np.random.default_rng(0).integers(-32768, 32768, int(secondi * FREQUENZA), dtype=np.int16)
    for da, a in pause:
        dati[int(da * FREQUENZA):int(a * FREQUENZA)] = 0
    return dati


def test_blocchi_tagliati_nelle_pause_senza_perdere_audio(monkeypatch):
    motore, modello = motore_finto(monkeypatch)
    # la pausa a 20 s è lontana dalla fine del blocco: non si taglia lì
    segmenti = list(motore.segmenti(rumore(150, (20, 21), (53, 53.6), (108, 108.6)), "it", []))
    tagli = [a for a, _, _ in segmenti[1:]]
    assert len(tagli) == 2 and 53 < tagli[0] < 53.6 and 108 < tagli[1] < 108.6
    assert [b for _, b, _ in segmenti] == [*tagli, 150]          # ogni blocco inizia dove finisce il precedente
    assert [t for _, _, t in segmenti] == ["blocco 1", "blocco 2", "blocco 3"]


def test_ultimo_blocco_mai_di_pochi_secondi(monkeypatch):
    motore, modello = motore_finto(monkeypatch)
    list(motore.segmenti(rumore(65), "it", []))
    assert modello.blocchi == [65]
    list(motore.segmenti(rumore(71), "it", []))
    assert len(modello.blocchi) == 3 and modello.blocchi[-1] > 10


def test_lingua_automatica_una_sola_per_file(monkeypatch):
    # nel primo blocco quasi nessuno parla: la lingua riconosciuta lì non vale per il resto del file
    motore, modello = motore_finto(monkeypatch, riconosciute=[("en", 2), ("it", 50), ("en", 50), ("en", 50)])
    list(motore.segmenti(rumore(230), None, []))
    assert modello.lingue == [None, None, "it", "it"]


def test_wav_letto_dal_disco(tmp_path):
    campioni = rumore(1)
    info = b"INFOISFT" + struct.pack("<I", 4) + b"Lavf"          # ffmpeg scrive questo blocco prima dei campioni
    corpo = (b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, FREQUENZA, FREQUENZA * 2, 2, 16)
             + b"LIST" + struct.pack("<I", len(info)) + info + b"data" + struct.pack("<I", campioni.nbytes)
             + campioni.tobytes())
    (tmp_path / "a.wav").write_bytes(b"RIFF" + struct.pack("<I", len(corpo)) + corpo)
    letti = leggi_wav(tmp_path / "a.wav")
    assert isinstance(letti, np.memmap)                           # mappato, non caricato in RAM
    assert np.array_equal(letti, campioni)
