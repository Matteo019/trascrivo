// La chat con Claude accanto al testo: lui fa le domande su quello che non ha capito, e con le risposte sistema il
// riassunto. Come il resto si sfoglia a pagine; la pagina giusta si apre da sola.

import { $, api, el, messaggio } from "./comune.js";
import { inNodi } from "./markdown.js";
import { creaBarra } from "./pagine.js";

let id = null;                 // il testo di cui si parla; null = chat chiusa
let ultima = null;             // l'ultima risposta del server
let timer = 0, pagina = 0;
let cambiato = () => {};       // il riassunto è stato riscritto

const barra = creaBarra((passo) => vaiA(pagina + passo), "della-chat");
$("chat-testi").parentElement.after(barra.nodo);

const passo = () => $("chat-testi").clientWidth + (parseFloat(getComputedStyle($("chat-testi")).columnGap) || 0);
function vaiA(n) {
  const foglio = $("chat-testi"), quante = Math.max(1, Math.ceil((foglio.scrollWidth + passo() - foglio.clientWidth) / passo() - 0.02));
  pagina = Math.max(0, Math.min(n, quante - 1));
  foglio.style.translate = `${-pagina * passo()}px 0`;
  barra.segna(pagina, quante);
}
const paginaDi = (nodo) => Math.round((nodo.getClientRects()[0].left - $("chat-testi").getBoundingClientRect().left) / passo());
new ResizeObserver(() => { if (id) inFondo(); }).observe($("chat-testi").parentElement);

// all'inizio dell'ultimo messaggio: se è lungo si legge da capo
function inFondo() {
  const ultimo = $("chat-testi").lastElementChild;
  if (ultimo?.getClientRects().length) vaiA(paginaDi(ultimo));
}

export const chatAperta = () => id !== null;

export async function apriChat(testo, quandoCambia) {
  id = testo;
  cambiato = quandoCambia;
  ultima = null;
  $("chat").hidden = false;
  $("chat-testi").replaceChildren();
  $("chat-scrivi").value = "";
  attesa("Apro la chat…");
  const letta = await chiama("GET");
  // aperta per la prima volta: comincia lui
  if (letta && !letta.messaggi.length && letta.chat === "ferma" && !letta.errore) await chiama("POST", {});
  if (id === testo && matchMedia("(pointer: fine)").matches) $("chat-scrivi").focus({ preventScroll: true });
}

export function chiudiChat() {
  clearTimeout(timer);
  id = null;
  $("chat").hidden = true;
  $("chat-testi").replaceChildren();
}

async function chiama(metodo, corpo) {
  const questo = id;
  clearTimeout(timer);
  let r;
  try { r = await api(metodo, `/api/job/${id}/claude`, corpo); } catch (e) {
    if (id !== questo) return null;
    if (ultima || metodo === "POST") messaggio(e.message);
    else { $("chat-testi").replaceChildren(el("p", { class: "chat-errore" }, e.message)); return null; }
    if (ultima && ultima.chat !== "ferma") timer = setTimeout(() => chiama("GET"), 5000);
    return null;
  }
  if (id !== questo) return null;
  const prima = ultima;
  ultima = r;
  disegna(prima);
  if (prima && r.riassunto_id !== prima.riassunto_id) cambiato();
  if (r.chat !== "ferma") timer = setTimeout(() => chiama("GET"), 2000);
  return r;
}

function disegna(prima) {
  const lavora = ultima.chat !== "ferma";
  $("chat-manda").disabled = lavora;
  const firma = (r) => JSON.stringify([r?.messaggi.length, r?.chat === "ferma", r?.errore, r?.stato]);
  if (prima && firma(prima) === firma(ultima)) return;
  $("chat-testi").replaceChildren(...ultima.messaggi.map((m) => el("div", { class: `fumetto di-${m.chi}` },
    ...(m.chi === "claude" ? inNodi(m.testo) : [el("p", {}, m.testo)]))));
  if (lavora) attesa(ultima.stato === "da_fare" || ultima.stato === "in_corso" ? "Prima preparo il riassunto, poi ti faccio le domande" : "Sto leggendo");
  else if (ultima.errore) {
    $("chat-testi").append(el("div", { class: "chat-errore" }, el("p", {}, ultima.errore),
      el("button", { class: "bottone", type: "button", onclick: () => chiama("POST", {}) }, "Riprova")));
  }
  inFondo();
}

function attesa(testo) {
  $("chat-testi").append(el("p", { class: "chat-attesa", role: "status" }, testo, el("i"), el("i"), el("i")));
}

$("form-chat").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const testo = $("chat-scrivi").value.trim();
  if (!testo || $("chat-manda").disabled) return;
  $("chat-manda").disabled = true;
  if (await chiama("POST", { testo })) $("chat-scrivi").value = "";
  else if (id) $("chat-manda").disabled = ultima !== null && ultima.chat !== "ferma";
});
$("chat-scrivi").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
  e.preventDefault();
  $("form-chat").requestSubmit();
});
