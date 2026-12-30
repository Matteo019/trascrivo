"""
I PDF da scaricare: una trascrizione, o un riassunto scritto in Markdown. A4, caratteri della pagina (Open Sans);
i segni che non ha, come frecce, greco e matematica, li mette DejaVu.
"""

import logging
import re
import unicodedata
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import TableBordersLayout
from fpdf.fonts import FontFace

FONT = Path(__file__).parent / "font"
SCRITTA, VERDE, GRIGIO = (22, 31, 25), (31, 107, 28), (86, 97, 91)
MARGINE, CORPO, RIGA = 22, 11, 6.2                     # mm, punti, mm
TITOLI = {1: (20, 9.5), 2: (15, 7.5), 3: (12.5, 6.8), 4: (11, 6.2)}
RIENTRO, COLONNA_ORE = 6, 20
_PEZZI = re.compile(r"\*\*(.+?)\*\*|__(.+?)__|`([^`]+)`|(?<![\w*])\*([^*\s](?:[^*]*[^*\s])?)\*(?![\w*])|"
                    r"\[([^\]]+)\]\([^)\s]+\)")
_SEPARATORE = re.compile(r"\s*\|?[\s:|-]+\|[\s:|-]*")

logging.getLogger("fontTools").setLevel(logging.ERROR)
logging.getLogger("fpdf").setLevel(logging.ERROR)            # i segni che mancano: nei log mai pezzi di testo


def _pulito(testo: str) -> str:
    return "".join(c if unicodedata.category(c)[0] != "C" else " " if c.isspace() else "" for c in testo)


class _Foglio(FPDF):
    def __init__(self, titolo: str):
        super().__init__(format="A4")
        for stile, file in (("", "OpenSans-Regular"), ("B", "OpenSans-Bold")):
            self.add_font("testo", stile, FONT / f"{file}.ttf")
        self.add_font("segni", "", FONT / "DejaVuSans-segni.ttf")
        self.set_fallback_fonts(["segni"], exact_match=False)
        self.set_margins(MARGINE, MARGINE)
        self.set_auto_page_break(True, MARGINE)
        self.set_title(_pulito(titolo))
        self.set_lang("it-IT")
        self.set_creator("Trascrivo")
        self.add_page()

    def footer(self):
        self.set_y(-14)
        self.stile(9, GRIGIO)
        self.set_x(MARGINE)
        self.cell(0, 5, f"{self.page_no()} / {{nb}}", align="C")

    def stile(self, punti: float = CORPO, colore: tuple = SCRITTA, forte: bool = False):
        self.set_font("testo", "B" if forte else "", punti)
        self.set_text_color(*colore)

    def scrivi(self, pezzi: list[tuple[bool, str]], rientro: float = 0, punti: float = CORPO, alta: float = RIGA,
               colore: tuple = SCRITTA, dopo: float = 2.4, davanti: str = ""):
        """Un blocco di testo con pezzi in grassetto. `davanti`: l'ora, il punto o il numero, nel rientro."""
        if self.will_page_break(alta):
            self.add_page()
        if davanti:
            self.stile(9 if rientro == COLONNA_ORE else punti, VERDE)
            self.set_x(MARGINE + rientro - (RIENTRO if rientro != COLONNA_ORE else rientro))
            self.cell(rientro, alta, davanti)
        self.set_left_margin(MARGINE + rientro)
        self.set_x(MARGINE + rientro)
        for forte, testo in pezzi:
            self.stile(punti, colore, forte)
            self.write(alta, _pulito(testo))
        self.set_left_margin(MARGINE)
        self.ln(alta + dopo)

    def titolo(self, testo: str, livello: int):
        punti, alta = TITOLI[livello]
        if self.will_page_break(alta + 3 * RIGA):             # un titolo non resta da solo in fondo alla pagina
            self.add_page()
        elif livello > 1:
            self.ln(2)
        self.scrivi([(True, testo)], 0, punti, alta, VERDE if livello == 2 else SCRITTA, 2.5)

    def tabella(self, righe: list[list[str]]):
        self.stile(10)
        self.set_draw_color(220, 227, 223)
        larghe = max(map(len, righe))
        with self.table(borders_layout=TableBordersLayout.HORIZONTAL_LINES, line_height=5.6, padding=1.5,
                        text_align="LEFT", headings_style=FontFace(emphasis="BOLD")) as t:
            for r in righe:
                t.row([_pulito("".join(x for _, x in _pezzi(c))) for c in r + [""] * (larghe - len(r))])
        self.ln(4)

    def finito(self) -> bytes:
        return bytes(self.output())


def _pezzi(testo: str) -> list[tuple[bool, str]]:
    """(grassetto, testo). Corsivo, codice e collegamenti diventano testo normale."""
    fatti, da = [], 0
    for m in _PEZZI.finditer(testo):
        fatti.append((False, testo[da:m.start()]))
        fatti.append((bool(m[1] or m[2]), next(g for g in m.groups() if g)))
        da = m.end()
    return [p for p in (*fatti, (False, testo[da:])) if p[1]]


def trascrizione(titolo: str, contenuto: list[tuple[str, str]]) -> bytes:
    """Titolo e paragrafi (ora, testo). L'ora, se c'è, sta nel margine."""
    f = _Foglio(titolo)
    if titolo:
        f.titolo(titolo, 1)
    for ora, testo in contenuto:
        f.scrivi([(False, testo)], COLONNA_ORE if ora else 0, davanti=ora)
    return f.finito()


def da_markdown(titolo: str, testo: str) -> bytes:
    """Lo stesso Markdown che la pagina mostra (web/js/markdown.js)."""
    f, righe, paragrafo, i = _Foglio(titolo), testo.split("\n"), [], 0

    def chiudi():
        if paragrafo:
            f.scrivi(_pezzi(" ".join(paragrafo)))
            paragrafo.clear()

    while i < len(righe):
        riga = righe[i]
        i += 1
        if riga.strip().startswith("|") and i < len(righe) and _SEPARATORE.fullmatch(righe[i]):
            chiudi()
            tabella = [riga]
            i += 1
            while i < len(righe) and righe[i].strip().startswith("|"):
                tabella.append(righe[i])
                i += 1
            f.tabella([[c.strip() for c in r.strip().strip("|").split("|")] for r in tabella])
        elif m := re.fullmatch(r"(#{1,6})\s+(.+?)\s*#*", riga):
            chiudi()
            f.titolo("".join(t for _, t in _pezzi(m[2])), min(4, len(m[1])))
        elif m := re.fullmatch(r"(\s*)([-*+]|\d+[.)])\s+(.+)", riga):
            chiudi()
            f.scrivi(_pezzi(m[3]), RIENTRO * (2 if len(m[1]) > 1 else 1), dopo=1,
                     davanti=m[2] if m[2][0].isdigit() else "•")
        elif not riga.strip() or re.fullmatch(r"\s*([-*_])(\s*\1){2,}\s*|\s*```.*", riga):
            chiudi()
        else:
            paragrafo.append(re.sub(r"^>\s?", "", riga.strip()))
    chiudi()
    return f.finito()
