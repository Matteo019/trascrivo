// Cose usate da tutte le pagine: chiamate al server, elementi, date, messaggi, domande.

import { inFila, vaVia } from "./moto.js";

export const $ = (id) => document.getElementById(id);
export const sessione = { io: null };       // utente corrente, con il token CSRF

// `comunque`: la richiesta parte anche se la pagina si sta chiudendo
export async function api(metodo, percorso, corpo, comunque = false) {
  const opzioni = { method: metodo, headers: {}, credentials: "same-origin", keepalive: comunque };
  if (sessione.io) opzioni.headers["X-CSRF"] = sessione.io.csrf;
  if (corpo !== undefined) {
    opzioni.headers["Content-Type"] = "application/json";
    opzioni.body = JSON.stringify(corpo);
  }
  let r;
  try { r = await fetch(percorso, opzioni); } catch { throw new Error("Server non raggiungibile: verificare la connessione."); }
  const tipo = r.headers.get("content-type") ?? "";
  const dati = tipo.includes("json") ? await r.json() : tipo.includes("zip") ? await r.blob() : null;
  if (r.status === 401 && percorso !== "/api/accesso") {
    document.dispatchEvent(new Event("scollegato"));
    throw new Error("Sessione scaduta: effettuare nuovamente l'accesso.");
  }
  if (!r.ok) throw new Error(typeof dati?.detail === "string" ? dati.detail : `Il server ha risposto con un errore (${r.status}).`);
  return dati;
}

export function el(tag, attributi = {}, ...figli) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attributi)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...figli.filter((f) => f !== null && f !== undefined));
  return e;
}

const SVG = "http://www.w3.org/2000/svg";
export function icona(nome) {
  const s = document.createElementNS(SVG, "svg"), u = document.createElementNS(SVG, "use");
  s.setAttribute("class", "icona");
  s.setAttribute("aria-hidden", "true");
  u.setAttribute("href", `#i-${nome}`);
  s.append(u);
  return s;
}

// --- numeri e date ---------------------------------------------------------------

export const minuti = (s) => (s == null ? "" : s < 60 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);
// tempi lunghi: «3 h 20 min»
export const durata = (s) => (s < 3600 ? minuti(s) : `${Math.floor(s / 3600)}\u00a0h${Math.round((s % 3600) / 60) ? ` ${Math.round((s % 3600) / 60)}\u00a0min` : ""}`);
const numero = (n, cifre = 0) => n.toLocaleString("it-IT", { maximumFractionDigits: cifre, useGrouping: "always" });
// numero e unità restano sulla stessa riga (spazio che non va a capo)
export const parole = (n) => (n === 1 ? "1\u00a0parola" : `${numero(n)}\u00a0parole`);
export const testiInTutto = (n) => (n === 1 ? "1\u00a0testo" : `${numero(n)}\u00a0testi`);
export const peso = (b) => (b < 1024 ? `${b}\u00a0byte` : b < 1024 ** 2 ? `${numero(b / 1024, b < 10240 ? 1 : 0)}\u00a0KB` : `${numero(b / 1024 ** 2, 1)}\u00a0MB`);
export const PUNTO = "\u00a0· ";                // tra i dettagli: si va a capo dopo il punto, mai prima
export const giorno = (iso) => new Date(iso).toLocaleDateString("it-IT", { weekday: "long", day: "numeric", month: "long" });
export const data = (iso) => new Date(iso).toLocaleString("it-IT", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export const percento = (j) => (j.durata_s ? Math.min(100, Math.round((100 * j.avanzamento_s) / j.durata_s)) : 0);
export const attivo = (j) => j.stato === "in_coda" || j.stato === "in_elaborazione";

export function orario(secondi) {
  const s = Math.floor(secondi), due = (n) => String(n).padStart(2, "0");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${due(Math.floor(s / 60) % 60)}:${due(s % 60)}` : `${Math.floor(s / 60)}:${due(s % 60)}`;
}

export function giorniRimasti(iso) {
  const g = Math.ceil((new Date(iso) - Date.now()) / 86400000);
  return { giorni: g, testo: g > 1 ? `scade tra ${g} giorni` : "scade in meno di un giorno" };
}

// senza maiuscole, accenti e a capo, lettera per lettera: le posizioni restano quelle del testo vero
export const semplice = (t) => t.replace(/[^\x00-\x7f]/gu, (c) => {
  const s = c.normalize("NFD")[0];
  return s.length === c.length ? s : c;
}).replace(/[\t\n]/g, " ").toLowerCase();

// --- elenchi che si aggiornano spesso ---------------------------------------------------

// Rifà solo le righe cambiate, e chi ha il fuoco lo tiene. `firma` dice da cosa dipende l'aspetto di una riga.
export function disegnaElenco(elenco, voci, firma, riga) {
  const vecchie = new Map([...elenco.children].map((li) => [li.dataset.id, li]));
  const conGente = elenco.children.length > 0;
  voci.forEach((v, i) => {
    const adesso = JSON.stringify(firma(v));
    let li = vecchie.get(v.id);
    if (li?.firma !== adesso) {
      const nuova = riga(v);
      Object.assign(nuova, { firma: adesso }).dataset.id = v.id;
      if (!li && conGente) requestAnimationFrame(() => inFila([nuova]));
      if (li) {
        const fuoco = li.contains(document.activeElement) && document.activeElement.dataset.azione;
        li.replaceWith(nuova);
        if (fuoco) nuova.querySelector(`[data-azione=${fuoco}]`)?.focus({ preventScroll: true });
      }
      li = nuova;
    }
    if (elenco.children[i] !== li) elenco.insertBefore(li, elenco.children[i] || null);
    vecchie.delete(v.id);
  });
  if (vecchie.size < 4) vecchie.forEach(vaVia);        // cambiando filtro ne spariscono tante: lì sarebbe confusione
  vecchie.forEach((li) => li.remove());
}

export function tondo(disegno, etichetta, azione, onclick) {
  return el("button", { class: "tondo", type: "button", title: etichetta.split(" «")[0], "aria-label": etichetta, "data-azione": azione, onclick }, icona(disegno));
}

// --- messaggi e domande --------------------------------------------------------------

// Un messaggio in basso, per il tempo di leggerlo. Con `rimedio` ha anche un bottone, per esempio Annulla
let timerMessaggio;
export function messaggio(testo, rimedio, fai, durata = Math.max(5000, 90 * testo.length)) {
  $("messaggio").replaceChildren(el("span", {}, testo),
    ...(rimedio ? [el("button", { type: "button", onclick: () => { zitto(); fai(); } }, rimedio)] : []));
  $("messaggio").classList.add("visibile");
  clearTimeout(timerMessaggio);
  timerMessaggio = setTimeout(zitto, durata);
}
export function zitto() { $("messaggio").classList.remove("visibile"); }

// true se si conferma. Al posto di confirm(), con parole precise sul bottone
export function chiedi(domanda, dettagli, conferma) {
  const d = $("dialogo-domanda");
  $("domanda").textContent = domanda;
  $("domanda-dettagli").textContent = dettagli;
  $("domanda-si").textContent = conferma;
  d.returnValue = "no";
  d.showModal();
  return new Promise((risolvi) => d.addEventListener("close", () => risolvi(d.returnValue === "si"), { once: true }));
}

// clic fuori dal riquadro: chiude, come Esc
for (const d of document.querySelectorAll("dialog")) {
  d.addEventListener("click", (e) => {
    const r = d.getBoundingClientRect();
    if (e.target === d && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) d.close();
  });
}
