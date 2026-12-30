// I progetti della raccolta, ognuno con il suo colore e il suo glossario. Come nel server e nel programma per PC.

import { $, api, chiedi, el, messaggio, sessione } from "./comune.js";

export let progetti = [];

export const nomeProgetto = (id) => progetti.find((c) => c.id === id)?.nome;

// il colore segue l'ordine di creazione: un progetto nuovo non cambia quello degli altri
export function colore(id) {
  const i = progetti.map((c) => c.id).sort((a, b) => a - b).indexOf(id);
  return i < 0 ? "colore-no" : `colore-${i % 8}`;
}

// le voci di una <select> con la stessa scelta di prima, se c'è ancora
export function riempi(select, scelta = select.value) {
  // senza sceglierlo, l'argomento e la sua cartella li trova Claude insieme al riassunto
  const vuota = select.id === "progetto" && sessione.io?.agente && !sessione.io.lavoro ? "Automatico" : "Nessuno";
  select.replaceChildren(el("option", { value: "" }, vuota), ...progetti.map((c) => el("option", { value: c.id }, c.nome)));
  select.closest("label").hidden = !progetti.length;        // finché non ce n'è uno non c'è niente da scegliere
  select.value = progetti.some((c) => String(c.id) === String(scelta)) ? scelta : "";
}

export async function caricaProgetti() {
  progetti = await api("GET", "/api/progetti");
  riempi($("progetto"));
  // l'elenco si rifà quando se ne salva uno: quello che si sta scrivendo negli altri resta
  const scritte = new Map([...$("elenco-progetti").children].map((li) => [li.progetto, li.scritta()]));
  $("elenco-progetti").replaceChildren(...progetti.map((c) => modulo(c, scritte.get(c.id))));
  const quale = $("quale-progetto").value;
  $("quale-progetto").replaceChildren(el("option", { value: "" }, "Nuovo progetto"), ...progetti.map((c) => el("option", { value: c.id }, c.nome)));
  $("quale-progetto").value = progetti.some((c) => String(c.id) === quale) ? quale : "";
  mostraModulo();
  document.dispatchEvent(new Event("progetti"));
}

// un modulo alla volta, quello scelto in alto
function mostraModulo() {
  const quale = $("quale-progetto").value;
  $("quale-progetto").closest("label").hidden = !progetti.length;
  $("form-progetto").hidden = quale !== "";
  for (const li of $("elenco-progetti").children) li.hidden = String(li.progetto) !== quale;
}
$("quale-progetto").addEventListener("change", mostraModulo);

// null se il server dice di no; l'errore lo mostra chi chiama
export async function creaProgetto(nome, glossario = "") {
  const nuovo = await api("POST", "/api/progetti", { nome, glossario });
  await caricaProgetti();
  return nuovo;
}

// `scritta`: nome e glossario non ancora salvati, da rimettere
function modulo(c, scritta) {
  const nome = el("input", { maxlength: 100, required: true, autocomplete: "off" }), glossario = el("textarea", { rows: 2, maxlength: 5000 });
  const adesso = () => ({ nome: nome.value, glossario: glossario.value });
  nome.value = (scritta ?? c).nome;
  glossario.value = (scritta ?? c).glossario;
  const li = el("li", {}, el("form", {
    class: `progetto ${colore(c.id)}`,
    onsubmit: (ev) => {
      ev.preventDefault();
      prova(async () => {
        Object.assign(c, await api("PUT", `/api/progetti/${c.id}`, adesso()));
        nome.value = c.nome;
        await caricaProgetti();
        messaggio("Progetto salvato.");
      });
    },
  }, el("label", {}, "Nome ", nome), el("label", {}, "Glossario ", glossario),
  el("div", { class: "azioni" },
    el("button", { class: "bottone", type: "button", onclick: () => elimina(c) }, "Elimina"),
    el("button", { class: "bottone", type: "submit" }, "Salva"))));
  li.progetto = c.id;
  li.scritta = () => (nome.value !== c.nome || glossario.value !== c.glossario ? adesso() : undefined);
  return li;
}

async function elimina(c) {
  if (!await chiedi(`Eliminare il progetto «${c.nome}»?`, "Il glossario verrà eliminato. I testi contenuti resteranno nella raccolta, senza progetto.", "Elimina")) return;
  await prova(async () => { await api("DELETE", `/api/progetti/${c.id}`); await caricaProgetti(); });
}

async function prova(azione) {
  $("errore-progetti").textContent = "";
  try { return await azione(); } catch (e) { $("errore-progetti").textContent = e.message; }
}

$("gestisci-progetti").addEventListener("click", () => {
  $("errore-progetti").textContent = "";
  $("glossari-automatico").hidden = !sessione.io?.agente || sessione.io.lavoro;
  $("dialogo-progetti").showModal();
});

$("form-progetto").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  const nuovo = await prova(() => creaProgetto(f.get("nome"), f.get("glossario")));
  if (!nuovo) return;
  ev.target.reset();
  messaggio(`Progetto «${nuovo.nome}» creato.`);
  $("progetto").value = nuovo.id;           // il prossimo audio è quasi sempre per il progetto appena creato
});
