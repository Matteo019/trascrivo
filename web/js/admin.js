// Amministrazione: utenti con i loro utilizzi, coda di tutti, inviti. Solo conti: mai titoli o testi degli altri.

import { $, api, attivo, chiedi, data, durata, el, giorno, messaggio, minuti, percento, peso, PUNTO, sessione } from "./comune.js";
import { creaPagine } from "./pagine.js";

const STATI = { in_coda: "in coda", in_elaborazione: "in elaborazione", completato: "completata", errore: "errore", annullato: "annullata" };
const SCHEDE = ["utenti", "coda", "inviti"];
let timer = 0;

for (const s of SCHEDE) creaPagine($(`admin-${s}`).parentElement, () => [...$(`admin-${s}`).children]);

export function apriAdmin() { aggiorna(); }

export function chiudiAdmin() {
  clearTimeout(timer);
  $("link-invito").hidden = true;
  $("link-invito").replaceChildren();
}

for (const b of document.querySelectorAll("[data-scheda]")) {
  b.addEventListener("click", () => {
    for (const altro of document.querySelectorAll("[data-scheda]")) {
      altro.setAttribute("aria-pressed", String(altro === b));
      $(`scheda-${altro.dataset.scheda}`).hidden = altro !== b;
    }
  });
}

async function aggiorna() {
  clearTimeout(timer);
  try {
    const [utenti, coda, inviti] = await Promise.all(SCHEDE.map((s) => api("GET", `/api/admin/${s}`)));
    disegna("utenti", utenti, rigaUtente);
    disegna("coda", coda, rigaCoda, "Nessun lavoro nelle ultime 24 ore.");
    disegna("inviti", inviti, rigaInvito, "Nessun invito in attesa.");
    numeri(utenti);
  } catch (e) { if (sessione.io) messaggio(e.message); }
  if (sessione.io && !$("vista-admin").hidden) timer = setTimeout(aggiorna, 5000);
}

// si ridisegna solo se è cambiato qualcosa, e mai sotto le dita di chi sta scrivendo una priorità
function disegna(nome, righe, riga, vuoto) {
  const elenco = $(`admin-${nome}`), firma = JSON.stringify(righe);
  if (elenco.firma === firma || elenco.contains(document.activeElement)) return;
  elenco.firma = firma;
  elenco.replaceChildren(...(righe.length || !vuoto ? righe.map(riga) : [el("li", {}, el("p", { class: "corpo" }, vuoto))]));
}

function numeri(utenti) {
  const somma = (campo) => utenti.reduce((s, u) => s + u[campo], 0);
  const voci = [[utenti.length, utenti.length === 1 ? "utente" : "utenti"], [somma("file_mese"), "file in 30 giorni"],
    [durata(somma("secondi_mese")), "di audio in 30 giorni"], [peso(somma("spazio")), "di testi salvati"]];
  $("numeri").replaceChildren(...voci.map(([n, cosa]) => el("p", {}, el("b", {}, String(n)), cosa)));
}

async function azione(metodo, percorso, corpo, ...domanda) {
  if (domanda.length && !await chiedi(...domanda)) return;
  try { await api(metodo, percorso, corpo); } catch (e) { messaggio(e.message); return; }
  messaggio("Fatto.");
  document.activeElement?.blur();
  aggiorna();
}

const bottone = (testo, onclick) => el("button", { class: "bottone", type: "button", onclick }, testo);

function rigaCoda(j) {
  const azioni = el("div", { class: "azioni" });
  if (j.stato === "in_coda") {
    const p = el("input", { type: "number", min: -100, max: 100, value: j.priorita, "aria-label": `Priorità del lavoro di ${j.proprietario}` });
    azioni.append(p, bottone("Imposta", () => azione("PUT", `/api/admin/job/${j.id}/priorita`, { priorita: Number(p.value) })));
  }
  if (attivo(j)) {
    azioni.append(bottone("Annulla", () => azione("POST", `/api/job/${j.id}/annulla`, undefined,
      `Annullare il lavoro di ${j.proprietario}?`, "La trascrizione verrà interrotta e l'audio eliminato.", "Interrompi trascrizione")));
  }
  const stato = j.stato === "in_elaborazione" ? `in elaborazione, ${percento(j)}%` : j.errore || STATI[j.stato];
  return el("li", { class: `stato-${j.stato}` },
    el("div", { class: "corpo" }, el("p", { class: "titolo" }, j.proprietario),
      el("p", { class: "dettagli" }, el("b", {}, stato), PUNTO, data(j.creato_il), PUNTO, minuti(j.durata_s), PUNTO, `priorità ${j.priorita}`)), azioni);
}

function rigaInvito(i) {
  return el("li", {}, el("div", { class: "corpo" }, el("p", { class: "titolo" }, i.email),
    el("p", { class: "dettagli" }, `${i.lavoro ? "modalità privata, " : ""}in attesa, scade ${giorno(i.scade_il)}`)),
  el("div", { class: "azioni" }, bottone("Revoca", () => azione("DELETE", `/api/admin/inviti/${i.id}`, undefined,
    `Revocare l'invito per ${i.email}?`, "Il link cesserà immediatamente di essere valido.", "Revoca"))));
}

const quanti = (n) => `${n} file`;

function rigaUtente(u) {
  const stesso = u.email === sessione.io.email;
  return el("li", { class: u.attivo ? "stato-in_elaborazione" : null },
    el("div", { class: "corpo" }, el("p", { class: "titolo" }, u.nome || u.email),
      el("p", { class: "dettagli" }, el("b", {}, !u.attivo ? "disattivato" : u.ruolo === "admin" ? "amministratore" : u.lavoro ? "modalità privata" : "utente"), u.nome ? PUNTO : null, u.nome ? u.email : null, PUNTO,
        u.ultimo_uso ? `ultimo uso ${data(u.ultimo_uso)}` : "nessun accesso",
        u.ruolo === "admin" ? null : PUNTO, u.ruolo === "admin" ? null : u.termini_il ? `termini accettati ${data(u.termini_il)}` : "termini da accettare"),
      el("p", { class: "dettagli" }, "30 giorni: ", el("b", {}, `${quanti(u.file_mese)}, ${durata(u.secondi_mese)}`), PUNTO, `totale: ${quanti(u.file_totali)}, ${durata(u.secondi_totali)}`,
        el("span", { class: "solo-largo" }, PUNTO, `oggi: ${u.job_oggi}`, PUNTO, `testi salvati: ${u.testi}, ${peso(u.spazio)}`))),
    el("div", { class: "azioni" }, bottone("Limiti", () => apriLimiti(u)),
      stesso ? null : u.attivo ? bottone("Disattiva", () => azione("PUT", `/api/admin/utenti/${u.id}`, { ...u, attivo: false }, `Disattivare ${u.email}?`, "L'utente verrà disconnesso immediatamente e non potrà più accedere.", "Disattiva"))
        : bottone("Riattiva", () => azione("PUT", `/api/admin/utenti/${u.id}`, { ...u, attivo: true }, `Riattivare ${u.email}?`, "L'utente potrà accedere nuovamente con la propria password.", "Riattiva")),
      stesso ? null : bottone("Elimina", () => azione("DELETE", `/api/admin/utenti/${u.id}`, undefined, `Eliminare definitivamente ${u.email}?`,
        "Verranno eliminati l'account e tutti i contenuti: audio, testi, riassunti, chat e progetti. L'operazione è irreversibile.", "Elimina definitivamente"))));
}

function apriLimiti(u) {
  const f = $("form-limiti");
  $("limiti-titolo").textContent = `Limiti di ${u.nome || u.email}`;
  for (const campo of ["max_mb", "max_minuti", "max_job_giorno"]) f.elements[campo].value = u[campo] ?? "";
  f.onsubmit = (ev) => {
    ev.preventDefault();
    $("dialogo-limiti").close();
    azione("PUT", `/api/admin/utenti/${u.id}`, { attivo: u.attivo, ...Object.fromEntries(new FormData(f)) });
  };
  $("dialogo-limiti").showModal();
}
$("chiudi-limiti").addEventListener("click", () => $("dialogo-limiti").close());

$("form-nuovo-invito").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const invito = await api("POST", "/api/admin/inviti", { email: ev.target.elements.email.value, lavoro: ev.target.elements.lavoro.checked });
    const link = `${location.origin}/#invito=${invito.token}`;
    $("link-invito").replaceChildren(
      el("p", {}, `Link per ${invito.email}: utilizzabile una sola volta, scade ${giorno(invito.scade_il)}. Il servizio non invia email: trasmettere il link al destinatario.`),
      el("code", {}, link),
      bottone("Copia link", async () => {
        try { await navigator.clipboard.writeText(link); messaggio("Link copiato."); } catch { messaggio("Copia non consentita dal browser: selezionare il link manualmente."); }
      }));
    $("link-invito").hidden = false;
    ev.target.reset();
    aggiorna();
  } catch (e) { messaggio(e.message); }
});
