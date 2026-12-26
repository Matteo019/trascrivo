// Niente scorrimento: quello che non sta nello schermo si divide in pagine, con i tasti avanti e indietro.
// Valgono anche le frecce e Pag su / Pag giù della tastiera.

import { el, icona } from "./comune.js";

const barre = [];

// I due tasti e «2 di 5». `vai(passo)` cambia pagina
export function creaBarra(vai, classe = "") {
  const tasto = (disegno, nome, passo) => el("button", { class: "bottone", type: "button", "aria-label": nome, title: nome, onclick: () => vai(passo) }, icona(disegno));
  const prima = tasto("prima", "Pagina precedente", -1), dopo = tasto("dopo", "Pagina successiva", 1), dove = el("span", { role: "status" });
  const nodo = el("div", { class: `pagine ${classe}`, hidden: true }, prima, dove, dopo);
  const barra = {
    nodo, vai,
    segna(pagina, quante) {
      nodo.hidden = quante < 2;
      const testo = quante < 2 ? "" : `${pagina + 1} di ${quante}`;
      if (dove.textContent !== testo) dove.textContent = testo;
      prima.disabled = pagina === 0;
      dopo.disabled = pagina >= quante - 1;
    },
  };
  if (!classe) barre.push(barra);
  return barra;
}

document.addEventListener("keydown", (e) => {
  const passo = { ArrowLeft: -1, PageUp: -1, ArrowRight: 1, PageDown: 1 }[e.key];
  if (!passo || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
  if (e.target.matches("input:not([type=checkbox]), textarea, select, [contenteditable]")) return;
  const aperto = document.querySelector("dialog[open]");
  const barra = barre.find((b) => b.nodo.offsetParent && (!aperto || aperto.contains(b.nodo)));
  if (!barra) return;
  e.preventDefault();
  barra.vai(passo);
});

// Divide in pagine le voci dentro `spazio`, tante quante ce ne stanno. `quante`: un numero fisso, dove lo spazio
// non ha un'altezza sua. `inRiga`: una accanto all'altra. `scelta`: la voce da tenere in vista quando si ridisegna.
export function creaPagine(spazio, voci, { quante = 0, inRiga = false, scelta = null } = {}) {
  let pagina = 0, gruppi = [], toccata = null;             // l'ultima voce toccata, finché non si gira pagina
  const barra = creaBarra((passo) => mostra(pagina + passo, true), inRiga ? "in-riga" : "");
  spazio.after(barra.nodo);

  function raggruppa(tutte) {
    if (quante) return Array.from({ length: Math.ceil(tutte.length / quante) }, (_, i) => tutte.slice(quante * i, quante * (i + 1)));
    const massimo = (inRiga ? spazio.clientWidth : spazio.clientHeight) - 3, fatti = [];
    let inizio = 0;
    for (const v of tutte) {
      const r = v.getBoundingClientRect(), da = inRiga ? r.left : r.top, a = inRiga ? r.right : r.bottom;
      if (!fatti.length || a - inizio > massimo) { fatti.push([]); inizio = da; }
      fatti.at(-1).push(v);
    }
    return fatti;
  }

  function mostra(n, girata = false) {
    const nuova = Math.max(0, Math.min(n, gruppi.length - 1));
    if (girata && nuova === pagina) return;
    if (girata) toccata = null;
    pagina = nuova;
    gruppi.forEach((g, i) => g.forEach((v) => { v.hidden = i !== pagina; }));
    barra.segna(pagina, gruppi.length);
    if (girata) spazio.animate([{ opacity: 0, transform: "translateX(12px)" }, { opacity: 1, transform: "none" }], { duration: 160, easing: "ease-out" });
  }

  function dividi(ridisegnato) {
    if (!spazio.offsetParent) return;                    // non si vede: si rifà quando compare
    const tutte = voci();
    // cambiando lo spazio si resta sulla voce toccata, o sulla prima della pagina
    const punto = tutte.find((v) => v === toccata) ?? gruppi[pagina]?.[0];
    for (const v of tutte) v.hidden = false;
    barra.segna(0, 1);
    gruppi = raggruppa(tutte);
    if (gruppi.length > 1 && !quante) { barra.segna(0, 2); gruppi = raggruppa(tutte); }      // i tasti occupano spazio anche loro
    const tenere = ridisegnato && scelta ? scelta() : punto;
    const tenuta = gruppi.findIndex((g) => g.includes(tenere));
    mostra(tenuta < 0 ? pagina : tenuta);
  }

  spazio.addEventListener("focusin", (e) => { toccata = voci().find((v) => v.contains(e.target)) ?? null; });
  new MutationObserver(() => dividi(true)).observe(spazio, { childList: true, subtree: true });
  new ResizeObserver(() => dividi(false)).observe(spazio);
  return { inizio() { pagina = 0; gruppi = []; toccata = null; dividi(false); } };
}
