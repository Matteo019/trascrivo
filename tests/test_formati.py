"""File da scaricare: contenuto, nomi sicuri, tempi."""

import io
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from trascrivo import formati, pdf

SEGMENTI = [(0.0, 4.0, "Buongiorno."), (4.5, 8.0, "Se a < b & b > 0, allora…"), (12.0, 15.25, "Nuovo argomento.")]


def crea(formato, segmenti=SEGMENTI, **kw):
    return formati.crea(formato, "Lezione <3>", segmenti, **kw).decode()


def test_txt_senza_tempi():
    assert crea("txt", tempi=False) == "Buongiorno. Se a < b & b > 0, allora…\n\nNuovo argomento.\n\n"
    assert crea("txt").startswith("[00:00:00] Buongiorno.")


def test_srt():
    assert crea("srt") == ("1\n00:00:00,000 --> 00:00:04,000\nBuongiorno.\n\n"
                           "2\n00:00:04,500 --> 00:00:08,000\nSe a < b & b > 0, allora…\n\n"
                           "3\n00:00:12,000 --> 00:00:15,250\nNuovo argomento.\n\n")


def test_vtt():
    testo = crea("vtt")
    assert testo.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:04.000\nBuongiorno.\n\n")
    assert "Se a &lt; b &amp; b &gt; 0, allora…" in testo                  # < apre un'etichetta nei .vtt


def test_sottotitoli_mai_piu_di_due_righe():
    lungo = " ".join(f"parola{i}" for i in range(60))
    blocchi = crea("srt", [(3600.0, 3660.0, lungo)]).strip().split("\n\n")
    assert len(blocchi) > 3
    fine = "01:00:00,000"
    for b in blocchi:
        _, tempi, *linee = b.split("\n")
        assert 1 <= len(linee) <= 2 and all(len(x) <= formati.SOTTOTITOLO_RIGA for x in linee)
        inizio, successivo = tempi.split(" --> ")
        assert inizio == fine and successivo > inizio                      # uno di seguito all'altro
        fine = successivo
    assert fine == "01:01:00,000"
    assert " ".join(" ".join(b.split("\n")[2:]) for b in blocchi) == lungo


@pytest.mark.parametrize("tempi", [True, False])
def test_docx(tempi):
    segmenti = [*SEGMENTI, (20.0, 21.0, "con\x0bun carattere vietato in XML")]
    with zipfile.ZipFile(io.BytesIO(formati.crea("docx", "Lezione <3>", segmenti, tempi))) as z:
        assert z.testzip() is None
        parti = {n: ET.fromstring(z.read(n)) for n in z.namelist()}      # noqa: S314 — XML scritto da noi
    assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"} <= set(parti)
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragrafi = ["".join(t.text for t in p.iter(f"{w}t")) for p in parti["word/document.xml"].iter(f"{w}p")]
    ore = ("00:00:00", "00:00:12", "00:00:20") if tempi else ("", "", "")
    assert paragrafi == ["Lezione <3>", f"{ore[0]}Buongiorno. Se a < b & b > 0, allora…", f"{ore[1]}Nuovo argomento.",
                         f"{ore[2]}con un carattere vietato in XML"]


def test_senza_testo():
    """Un audio dove nessuno parla: file validi, solo vuoti."""
    assert crea("srt", []) == "" and crea("vtt", []) == "WEBVTT\n\n" and formati.righe([]) == []
    assert formati.segmenti_di({"segmenti": None, "testo": "", "durata_s": 60}) == []
    zipfile.ZipFile(io.BytesIO(formati.crea("docx", "", [])))


@pytest.mark.parametrize(("titolo", "atteso"), [
    ("Lezione 3 – perché", "Lezione%203%20%E2%80%93%20perch%C3%A9.txt"),
    ("../../etc/passwd", "etc%20passwd.txt"),
    ('a"; filename="virus.exe', "a%20%3B%20filename%3D%20virus.exe.txt"),
    ("a\r\nSet-Cookie: x=1", "a%20Set-Cookie%20x%3D1.txt"),
    ("esempio\u202etxt.exe", "esempiotxt.exe.txt"),
    ("a\uff02 b\uff0fc", "a%EF%BC%82%20b%EF%BC%8Fc.txt"),          # virgolette e barra «larghe»
    ("  ...  ", "trascrizione.txt"),
    ("", "trascrizione.txt"),
    ("x" * 500, "x" * 100 + ".txt"),
])
def test_nome_del_file_sicuro(titolo, atteso):
    h = formati.allegato(titolo, "txt", "trascrizione")
    semplice, codificato = re.fullmatch(r"attachment; filename=\"([^\"\\\r\n]+)\"; filename\*=UTF-8''(\S+)", h).groups()
    assert codificato == atteso
    assert semplice.isascii() and semplice.endswith(".txt") and "/" not in semplice


def test_scarica_ogni_formato(utenti, job_completato_di_anna):
    anna, url = utenti["anna"], f"/api/job/{job_completato_di_anna}/testo"
    for formato, tipo in (("txt", "text/plain"), ("srt", "application/x-subrip"), ("vtt", "text/vtt"),
                          ("docx", "application/vnd.openxmlformats")):
        r = anna.get(url, params={"formato": formato})
        assert r.status_code == 200 and r.headers["content-type"].startswith(tipo)
        assert r.headers["cache-control"] == "no-store"
        assert f"Lezione%203%20%E2%80%93%20perch%C3%A9%20la%20derivata.{formato}" in r.headers["content-disposition"]
    assert "[00:00:00]" in anna.get(url).text and "[" not in anna.get(url, params={"tempi": 0}).text
    assert anna.get(url, params={"formato": "exe"}).status_code == 400


def test_md():
    assert crea("md") == ("# Lezione \\<3>\n\n**00:00:00** Buongiorno. Se a \\< b & b > 0, allora…\n\n"
                          "**00:00:12** Nuovo argomento.\n\n")
    detti = [(0, 1, "1. primo"), (10, 11, "# titolo *no*"), (20, 21, "3 per 4")]
    assert crea("md", detti, tempi=False).split("\n\n")[1:4] == ["1\\. primo", "\\# titolo \\*no\\*", "3 per 4"]


RIASSUNTO = """# Reti

**Argomento:** protocolli «TCP/IP»

## Nel dettaglio

- primo **punto** con `codice` e α → β ≥ 0 🙂
  - dentro
1. uno

| Nome | Cosa |
|---|---|
| Berti [?] | documenti |
| solo una |

> citato -- con due trattini
"""


def test_pdf():
    from pypdf import PdfReader

    def testo(dati):
        return [p.extract_text() for p in PdfReader(io.BytesIO(dati)).pages]
    lungo = [(i * 30.0, i * 30 + 5.0, f"Paragrafo {i}, perché così è più lungo. " * 5) for i in range(60)]
    pagine = testo(formati.crea("pdf", "Lezione <3>", lungo))
    assert len(pagine) > 3 and "Lezione <3>" in pagine[0] and "00:00:30" in pagine[0] and "perché così è più" in pagine[0]
    assert "Paragrafo 59" in pagine[-1] and f"{len(pagine)} / {len(pagine)}" in pagine[-1]
    assert "00:00" not in testo(formati.crea("pdf", "x", SEGMENTI, False))[0]
    [unica] = testo(pdf.da_markdown("Reti", RIASSUNTO))
    for pezzo in ("Reti", "«TCP/IP»", "primo punto con codice e α → β ≥ 0", "Berti [?]", "citato -- con due trattini"):
        assert pezzo in " ".join(unica.split()), pezzo
    assert "**" not in unica and "|" not in unica
    assert testo(formati.crea("pdf", "", []))                                  # nessuno parla: file valido, vuoto
