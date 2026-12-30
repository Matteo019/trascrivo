"""
I testi che escono dalla raccolta: .txt con o senza tempi, .md, .srt, .vtt, .docx, .pdf (pdf.py), e più .txt in un .zip.
Le trascrizioni sono segmenti (inizio_s, fine_s, testo).
Un .docx è uno zip con dentro XML.
"""

import datetime as dt
import hashlib
import io
import re
import textwrap
import unicodedata
import zipfile
from collections.abc import Iterable, Iterator
from html import escape
from itertools import pairwise
from urllib.parse import quote

from . import pdf
from .pipeline import PAUSA_PARAGRAFO_S, Segmento, formatta, ora, paragrafi

TITOLO_MAX = 150
TESTO_MAX = 3 * 2**20            # byte di un testo corretto nella pagina
SOTTOTITOLO_RIGA = 42            # due righe così per volta: la misura che si legge bene su uno schermo

TIPI = {
    "pdf": "application/pdf",
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "srt": "application/x-subrip; charset=utf-8",
    "vtt": "text/vtt; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def riga_pulita(testo: str) -> str:
    """Una riga sola, senza caratteri di controllo o invisibili: PostgreSQL, XML e i nomi dei file non li vogliono."""
    visibili = (c if unicodedata.category(c)[0] != "C" else " " if c.isspace() else "" for c in testo)
    return " ".join("".join(visibili).split())


def titolo_pulito(titolo: str) -> str:
    return riga_pulita(titolo[:1000])[:TITOLO_MAX].strip()


_CON_ORA = re.compile(r"\[(\d{1,4}):(\d\d):(\d\d)\] (.+)")


def senza_tempi(testo: str) -> bool:
    """Un .txt scritto a mano, senza nemmeno un'ora: ogni riga è un paragrafo."""
    return not any(map(_CON_ORA.fullmatch, testo.split("\n")))


def riscritto(testo: str, segmenti: list[Segmento]) -> str:
    """Il testo di un file corretto riga per riga, nella stessa forma: con le ore se le aveva."""
    if senza_tempi(testo):
        return "\n\n".join(t for _, _, t in segmenti) + "\n"
    return "".join(f"[{ora(a)}] {t}\n\n" for a, _, t in segmenti)


def unito(testo: str) -> str:
    """Tutto di fila, senza tempi né a capo: come la colonna testo_unito (migrazione 004)."""
    return re.sub(r"\s*\[\d+:\d\d:\d\d\]\s*|\s+", " ", testo)


_ACCENTI = str.maketrans("àáâäèéêëìíîïòóôöùúûü", "aaaaeeeeiiiioooouuuu")


def semplice(testo: str) -> str:
    """Minuscole senza accenti, lettera per lettera: le posizioni restano quelle del testo vero."""
    return "".join(b if len(b := c.lower()) == 1 else c for c in testo).translate(_ACCENTI)


def conta_parole(testo: str) -> int:
    return len(unito(testo).split())


def segmenti_di(job: dict) -> list[Segmento]:
    """
    I segmenti salvati con il testo. I job conclusi prima della migrazione 004 non li hanno: si ricavano dai
    paragrafi, ognuno dall'ora scritta all'inizio fino a poco prima del successivo.
    """
    if job["segmenti"] is not None:
        return [tuple(s) for s in job["segmenti"]]
    if senza_tempi(job["testo"]):
        return [(i * 10.0, i * 10.0 + 1, riga.strip()) for i, riga in
                enumerate(filter(str.strip, job["testo"].split("\n")))]
    trovati = []
    for riga in filter(str.strip, job["testo"].split("\n")):
        if m := _CON_ORA.fullmatch(riga):
            trovati.append([int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]), m[4]])
        elif trovati:                                    # una riga senza ora non si perde: sta con quella prima
            trovati[-1][1] += f" {riga.strip()}"
        else:
            trovati.append([0, riga.strip()])
    inizi = [a for a, _ in trovati]
    fini = [max(a + 1, b - PAUSA_PARAGRAFO_S) for a, b in pairwise(inizi)]
    fini += [max(a + 1, job["durata_s"] or 0) for a in inizi[-1:]]
    return [(float(a), float(b), t) for (a, t), b in zip(trovati, fini, strict=True)]


def righe(segmenti: list[Segmento], tempi: bool = True) -> list[dict]:
    """Per la pagina di lettura: una riga per segmento, con il segno dei capoversi."""
    return [{"inizio": a if tempi else None, "testo": t, "capoverso": i == 0}
            for p in paragrafi(segmenti) for i, (a, _, t) in enumerate(p)]


def versione(testo: str, segmenti: list[Segmento]) -> str:
    """Cambia ogni volta che cambia il testo: chi lo corregge dice da quale versione è partito."""
    return hashlib.sha256("\0".join([testo, *(t for _, _, t in segmenti)]).encode()).hexdigest()[:16]


# --- file da scaricare --------------------------------------------------------

def esporta(job: dict, formato: str, tempi: bool = True) -> bytes:
    """Il file di un testo della raccolta."""
    if formato == "txt" and tempi:
        return job["testo"].encode()
    return crea(formato, job["titolo"], segmenti_di(job), tempi)


def crea(formato: str, titolo: str, segmenti: list[Segmento], tempi: bool = True) -> bytes:
    contenuto = ((ora(p[0][0]) if tempi else "", _unito(p)) for p in paragrafi(segmenti))
    if formato == "docx":
        return _docx(titolo, list(contenuto))
    if formato == "pdf":
        return pdf.trascrizione(titolo, list(contenuto))
    if formato == "md":
        return _md(titolo, contenuto).encode()
    if formato == "srt":
        testo = "".join(f"{n}\n{_tempo(a, ',')} --> {_tempo(b, ',')}\n{t}\n\n"
                        for n, (a, b, t) in enumerate(_battute(segmenti), 1))
    elif formato == "vtt":
        testo = "WEBVTT\n\n" + "".join(f"{_tempo(a, '.')} --> {_tempo(b, '.')}\n{escape(t, quote=False)}\n\n"
                                       for a, b, t in _battute(segmenti))
    elif tempi:
        testo = formatta(segmenti)
    else:
        testo = "".join(f"{_unito(p)}\n\n" for p in paragrafi(segmenti))
    return testo.encode()


_VIETATI = re.compile(r'[\\/:*?"<>|%]+')


def nome_file(titolo: str, riserva: str) -> str:
    """Il titolo come nome di file, senza estensione: niente percorsi né nomi che Windows tiene per sé (CON, NUL…)."""
    nome = _VIETATI.sub(" ", riga_pulita(unicodedata.normalize("NFC", titolo)))
    nome = " ".join(nome.split()).strip(". ")[:100].rstrip(". ") or riserva
    return f"_{nome}" if re.match(r"(con|prn|aux|nul|com\d|lpt\d) *(\.|$)", nome, re.I) else nome


ITS = "ITS/"


def nome_cartella(progetto: str) -> str:
    """La cartella di un progetto. Solo le materie stanno un livello più giù, tutte dentro la stessa: «ITS/Reti»."""
    dentro = progetto.startswith(ITS) and progetto.removeprefix(ITS).strip()
    return ITS + nome_file(dentro, "Progetto") if dentro else nome_file(progetto, "Progetto")


def allegato(titolo: str, estensione: str, riserva: str) -> str:
    """Content-Disposition con il titolo come nome del file. Per i browser vecchi anche una versione solo ASCII."""
    nome = nome_file(titolo, riserva)
    # semplificando, certi caratteri diventano virgolette o barre: si tolgono di nuovo
    ascii_ = _VIETATI.sub(" ", unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode())
    ascii_ = ascii_.strip(". ") or riserva
    return f"attachment; filename=\"{ascii_}.{estensione}\"; filename*=UTF-8''{quote(f'{nome}.{estensione}', safe='')}"


def nomi_diversi(titoli: list[str], riserva: str = "testo") -> list[str]:
    """I nomi dentro lo .zip. I doppioni si numerano, contando uguali maiuscole e minuscole come fa Windows."""
    usati, nomi = set(), []
    for titolo in titoli:
        base = nome = nome_file(titolo, riserva)
        n = 1
        while nome.casefold() in usati:
            n += 1
            nome = f"{base} ({n})"
        usati.add(nome.casefold())
        nomi.append(f"{nome}.txt")
    return nomi


class _Pezzi(io.RawIOBase):
    """Il file in cui scrive lo zip: quello che c'è si prende e si spedisce, senza aspettare la fine."""

    def __init__(self):
        self.pezzi = []

    def write(self, dati) -> int:
        self.pezzi.append(bytes(dati))
        return len(dati)

    def prendi(self) -> bytes:
        dati, self.pezzi = b"".join(self.pezzi), []
        return dati


def zip_di(testi: Iterable[tuple[str, dt.datetime, bytes]]) -> Iterator[bytes]:
    """Uno .zip di (nome, data, contenuto) fatto strada facendo: in memoria sta un testo alla volta."""
    uscita = _Pezzi()
    with zipfile.ZipFile(uscita, "w") as z:
        for nome, quando, contenuto in testi:
            z.writestr(zipfile.ZipInfo(nome, quando.timetuple()[:6]), contenuto, zipfile.ZIP_DEFLATED)
            yield uscita.prendi()
    yield uscita.prendi()


def _unito(paragrafo: list[Segmento]) -> str:
    return " ".join(t for _, _, t in paragrafo)


def _tempo(secondi: float, separatore: str) -> str:
    ms = round(secondi * 1000)
    return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d}{separatore}{ms % 1000:03d}"


def _battute(segmenti: list[Segmento]) -> Iterator[Segmento]:
    """Sottotitoli di due righe al massimo: un segmento più lungo si divide, e così il suo tempo."""
    for inizio, fine, testo in segmenti:
        linee = textwrap.wrap(testo, SOTTOTITOLO_RIGA)
        per_carattere = (fine - inizio) / max(1, sum(map(len, linee)))
        for i in range(0, len(linee), 2):
            due = linee[i:i + 2]
            dopo = inizio + per_carattere * sum(map(len, due))
            yield inizio, dopo, "\n".join(due)
            inizio = dopo


def _md(titolo: str, contenuto: Iterable[tuple[str, str]]) -> str:
    def testo(t: str) -> str:                  # quello che è stato detto non deve sembrare un comando del Markdown
        t = re.sub(r"([\\`*_<\[])", r"\\\1", riga_pulita(t))
        return re.sub(r"^([#>+-]|\d+(?=[.)]))", lambda m: f"{m[1]}\\" if m[1].isdigit() else f"\\{m[1]}", t)

    capo = f"# {testo(titolo)}\n\n" if titolo else ""
    return capo + "".join(f"**{quando}** {testo(t)}\n\n" if quando else f"{testo(t)}\n\n" for quando, t in contenuto)


_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_PACCHETTO = "http://schemas.openxmlformats.org/package/2006"
_UFFICIO = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml"
_DOCX = {
    "[Content_Types].xml":
        f'<Types xmlns="{_PACCHETTO}/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="/word/document.xml" ContentType="{_WORD}.document.main+xml"/>'
        f'<Override PartName="/word/styles.xml" ContentType="{_WORD}.styles+xml"/></Types>',
    "_rels/.rels":
        f'<Relationships xmlns="{_PACCHETTO}/relationships">'
        f'<Relationship Id="rId1" Type="{_UFFICIO}/officeDocument" Target="word/document.xml"/></Relationships>',
    "word/_rels/document.xml.rels":
        f'<Relationships xmlns="{_PACCHETTO}/relationships">'
        f'<Relationship Id="rId1" Type="{_UFFICIO}/styles" Target="styles.xml"/></Relationships>',
    "word/styles.xml":
        f'<w:styles {_W}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" '
        'w:cs="Calibri"/><w:sz w:val="23"/><w:lang w:val="it-IT"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
        '<w:spacing w:after="180" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:spacing w:after="360" w:line="240" w:lineRule="auto"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="44"/></w:rPr></w:style></w:styles>',
}


def _docx(titolo: str, contenuto: list[tuple[str, str]]) -> bytes:
    """Titolo e paragrafi (ora, testo). L'ora, se c'è, sta nel margine: rientro sporgente e tabulazione."""
    def testo(t: str) -> str:
        return f'<w:t xml:space="preserve">{escape(riga_pulita(t), quote=False)}</w:t>'

    corpo = f'<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r>{testo(titolo)}</w:r></w:p>' if titolo else ""
    for quando, paragrafo in contenuto:
        margine = ""
        if quando:
            margine = ('<w:pPr><w:ind w:left="1247" w:hanging="1247"/></w:pPr><w:r><w:rPr><w:color w:val="767171"/>'
                       f'<w:sz w:val="19"/></w:rPr>{testo(quando)}<w:tab/></w:r>')
        corpo += f"<w:p>{margine}<w:r>{testo(paragrafo)}</w:r></w:p>"
    corpo += ('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1417" w:right="1417" w:bottom="1417" '
              'w:left="1417" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>')
    parti = {**_DOCX, "word/document.xml": f"<w:document {_W}><w:body>{corpo}</w:body></w:document>"}
    uscita = io.BytesIO()
    with zipfile.ZipFile(uscita, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, xml in parti.items():
            z.writestr(nome, f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>{xml}')
    return uscita.getvalue()
