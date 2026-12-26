// Le cartelle della raccolta, ognuna con il suo colore e il suo glossario. Nel server si chiamano progetti.

import { $, api, chiedi, el, messaggio } from "./comune.js";

export let cartelle = [];

export const nomeCartella = (id) => cartelle.find((c) => c.id === id)?.nome;

// il colore segue l'ordine di creazione: una cartella nuova non cambia quello delle altre
export function colore(id) {
  const i = cartelle.map((c) => c.id).sort((a, b) => a - b).indexOf(id);
  return i < 0 ? "colore-no" : `colore-${i % 8}`;
}

// le voci di una <select> con la stessa scelta di prima, se c'è ancora
export function riempi(select, scelta = select.value) {
  select.replaceChildren(el("option", { value: "" }, "Nessuna"), ...cartelle.map((c) => el("option", { value: c.id }, c.nome)));
  select.value = cartelle.some((c) => String(c.id) === String(scelta)) ? scelta : "";
}

function colora() {
  const scelta = Number($("cartella").value);
  $("cassetta-piastra").className = `cassetta ${scelta ? colore(scelta) : ""}`;
}
$("cartella").addEventListener("change", colora);

export async function caricaCartelle() {
  cartelle = await api("GET", "/api/progetti");
  riempi($("cartella"));
  colora();
  // l'elenco si rifà quando se ne salva una: quello che si sta scrivendo nelle altre resta
  const scritte = new Map([...$("elenco-cartelle").children].map((li) => [li.cartella, li.scritta()]));
  $("elenco-cartelle").replaceChildren(...cartelle.map((c) => modulo(c, scritte.get(c.id))));
  document.dispatchEvent(new Event("cartelle"));
}

// null se il server dice di no; l'errore lo mostra chi chiama
export async function creaCartella(nome, glossario = "") {
  const nuova = await api("POST", "/api/progetti", { nome, glossario });
  await caricaCartelle();
  return nuova;
}

// `scritta`: nome e glossario non ancora salvati, da rimettere
function modulo(c, scritta) {
  const nome = el("input", { maxlength: 100, required: true, autocomplete: "off" }), glossario = el("textarea", { rows: 2, maxlength: 5000 });
  const adesso = () => ({ nome: nome.value, glossario: glossario.value });
  nome.value = (scritta ?? c).nome;
  glossario.value = (scritta ?? c).glossario;
  const li = el("li", {}, el("form", {
    class: `cartella ${colore(c.id)}`,
    onsubmit: (ev) => {
      ev.preventDefault();
      prova(async () => {
        Object.assign(c, await api("PUT", `/api/progetti/${c.id}`, adesso()));
        nome.value = c.nome;
        await caricaCartelle();
        messaggio("Cartella salvata.");
      });
    },
  }, el("label", {}, "Nome ", nome), el("label", {}, "Glossario ", glossario),
  el("div", { class: "azioni" },
    el("button", { class: "bottone", type: "button", onclick: () => elimina(c) }, "Elimina"),
    el("button", { class: "bottone", type: "submit" }, "Salva"))));
  li.cartella = c.id;
  li.scritta = () => (nome.value !== c.nome || glossario.value !== c.glossario ? adesso() : undefined);
  return li;
}

async function elimina(c) {
  if (!await chiedi(`Eliminare la cartella «${c.nome}»?`, "Il glossario sparisce. I testi che ci sono dentro restano nella raccolta, senza cartella.", "Elimina")) return;
  await prova(async () => { await api("DELETE", `/api/progetti/${c.id}`); await caricaCartelle(); });
}

async function prova(azione) {
  $("errore-cartelle").textContent = "";
  try { return await azione(); } catch (e) { $("errore-cartelle").textContent = e.message; }
}

$("gestisci-cartelle").addEventListener("click", () => {
  $("errore-cartelle").textContent = "";
  $("dialogo-cartelle").showModal();
});

$("form-cartella").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  const nuova = await prova(() => creaCartella(f.get("nome"), f.get("glossario")));
  if (!nuova) return;
  ev.target.reset();
  $("cartella").value = nuova.id;           // il prossimo nastro è quasi sempre per la cartella appena creata
  colora();
});
