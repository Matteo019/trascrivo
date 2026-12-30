// Il Markdown dei riassunti e dei messaggi di Claude in elementi della pagina. Il testo resta testo: niente HTML.
// Dentro un blocco i pezzi in evidenza non si annidano, così la ricerca nel testo (lettura.js) li attraversa.

import { el } from "./comune.js";

const PEZZI = /\*\*(.+?)\*\*|__(.+?)__|`([^`]+)`|(?<![\w*])\*([^*\s](?:[^*]*[^*\s])?)\*(?![\w*])|\[([^\]]+)\]\([^)\s]+\)/g;

function pezzi(testo) {
  const fatti = [];
  let da = 0;
  for (const m of testo.matchAll(PEZZI)) {
    if (m.index > da) fatti.push(document.createTextNode(testo.slice(da, m.index)));
    const forte = m[1] ?? m[2];
    if (forte) fatti.push(el("b", {}, forte));
    else if (m[3]) fatti.push(el("code", {}, m[3]));
    else if (m[4]) fatti.push(el("em", {}, m[4]));
    else fatti.push(document.createTextNode(m[5]));
    da = m.index + m[0].length;
  }
  if (da < testo.length || !fatti.length) fatti.push(document.createTextNode(testo.slice(da)));
  return fatti;
}

const blocco = (tag, testo, classe = "") => el(tag, { class: `corpo ${classe}`.trim() }, ...pezzi(testo));
const celle = (riga) => riga.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

export function inNodi(testo) {
  const righe = testo.split("\n"), nodi = [];
  let paragrafo = [], lista = null;
  const chiudi = () => {
    if (paragrafo.length) nodi.push(blocco("p", paragrafo.join(" ")));
    paragrafo = [];
    lista = null;
  };
  for (let i = 0; i < righe.length; i++) {
    const riga = righe[i];
    let m;
    if (/^\s*```/.test(riga)) {
      chiudi();
      const codice = [];
      while (++i < righe.length && !/^\s*```/.test(righe[i])) codice.push(righe[i]);
      nodi.push(el("pre", { class: "corpo" }, codice.join("\n")));
    } else if (!riga.trim()) {
      if (paragrafo.length) chiudi();
    } else if ((m = riga.match(/^(#{1,6})\s+(.+?)\s*#*$/))) {
      chiudi();
      nodi.push(blocco(`h${Math.min(4, m[1].length + 1)}`, m[2]));
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(riga)) {
      chiudi();
      nodi.push(el("hr"));
    } else if ((m = riga.match(/^(\s*)([-*+]|\d+[.)])\s+(.+)$/))) {
      if (paragrafo.length) chiudi();
      const tag = /\d/.test(m[2]) ? "ol" : "ul", dentro = m[1].length > 1;
      if (!lista || (lista.localName !== tag && !dentro)) {
        lista = el(tag, tag === "ol" ? { start: parseInt(m[2], 10) } : {});
        nodi.push(lista);
      }
      lista.append(blocco("li", m[3], dentro ? "dentro" : ""));
    } else if (riga.trim().startsWith("|") && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(righe[i + 1] ?? "")) {
      chiudi();
      const tabella = el("table", {}, el("tr", {}, ...celle(riga).map((c) => blocco("th", c))));
      for (i += 2; righe[i]?.trim().startsWith("|"); i++) tabella.append(el("tr", {}, ...celle(righe[i]).map((c) => blocco("td", c))));
      i -= 1;
      nodi.push(tabella);
    } else if (lista && /^\s+/.test(riga)) {
      lista.lastElementChild.append(...pezzi(` ${riga.trim()}`));
    } else {
      lista = null;
      paragrafo.push(riga.trim().replace(/^>\s?/, ""));
    }
  }
  chiudi();
  return nodi;
}
