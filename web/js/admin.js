// Amministrazione: coda di tutti, inviti, utenti. Solo metadati: mai titoli o testi degli altri.

import { $, api, attivo, chiedi, data, el, giorno, messaggio, minuti, percento, sessione } from "./comune.js";

const STATI = { in_coda: "in coda", in_elaborazione: "in ascolto", completato: "completata", errore: "errore", annullato: "annullata" };
let timer = 0;

export async function apriAdmin() {
  clearTimeout(timer);
  await aggiorna(true);
}

export function chiudiAdmin() {
  clearTimeout(timer);
  $("link-invito").hidden = true;
  $("link-invito").replaceChildren();
}

// gli utenti si ridisegnano solo quando serve: altrimenti sparirebbe quello che si sta scrivendo nei limiti
async function aggiorna(tutto) {
  clearTimeout(timer);
  try {
    const [coda, inviti, utenti] = await Promise.all([api("GET", "/api/admin/coda"), api("GET", "/api/admin/inviti"),
      tutto ? api("GET", "/api/admin/utenti") : null]);
    if (!$("admin-coda").contains(document.activeElement)) {
      $("admin-coda").replaceChildren(...(coda.length ? coda.map(rigaCoda) : [el("li", {}, el("p", { class: "corpo" }, "Nessun lavoro."))]));
    }
    $("admin-inviti").replaceChildren(...inviti.map(rigaInvito));
    if (utenti) $("admin-utenti").replaceChildren(...utenti.map(rigaUtente));
  } catch (e) { messaggio(e.message); }
  if (sessione.io && !$("vista-admin").hidden) timer = setTimeout(aggiorna, 5000);
}

async function azione(metodo, percorso, corpo, ...domanda) {
  if (domanda.length && !await chiedi(...domanda)) return;
  try { await api(metodo, percorso, corpo); } catch (e) { messaggio(e.message); return; }
  messaggio("Fatto.");
  aggiorna(true);
}

const bottone = (testo, onclick) => el("button", { class: "bottone", type: "button", onclick }, testo);

function rigaCoda(j) {
  const azioni = el("div", { class: "azioni" });
  if (j.stato === "in_coda") {
    const p = el("input", { type: "number", min: -100, max: 100, value: j.priorita, "aria-label": `Priorità del lavoro di ${j.proprietario}` });
    azioni.append(p, bottone("Imposta", () => { p.blur(); azione("PUT", `/api/admin/job/${j.id}/priorita`, { priorita: Number(p.value) }); }));
  }
  if (attivo(j)) {
    azioni.append(bottone("Annulla", () => azione("POST", `/api/job/${j.id}/annulla`, undefined,
      `Annullare il lavoro di ${j.proprietario}?`, "L'audio viene cancellato e la trascrizione si ferma.", "Ferma la trascrizione")));
  }
  const stato = j.stato === "in_elaborazione" ? `in ascolto, ${percento(j)}%` : j.errore || STATI[j.stato];
  return el("li", { class: `stato-${j.stato}` },
    el("div", { class: "corpo" }, el("p", { class: "titolo" }, j.proprietario),
      el("p", { class: "dettagli" }, el("b", {}, stato), ` · ${data(j.creato_il)} · ${minuti(j.durata_s)} · priorità ${j.priorita}`)), azioni);
}

function rigaInvito(i) {
  return el("li", {}, el("div", { class: "corpo" }, el("p", { class: "titolo" }, i.email),
    el("p", { class: "dettagli" }, `invito in attesa · ${i.ruolo === "admin" ? "amministratore" : "utente"} · scade ${giorno(i.scade_il)}`)),
  el("div", { class: "azioni" }, bottone("Revoca", () => azione("DELETE", `/api/admin/inviti/${i.id}`, undefined,
    `Revocare l'invito per ${i.email}?`, "Il link smette subito di funzionare.", "Revoca"))));
}

function rigaUtente(u) {
  const campi = [["max_mb", "MB per file"], ["max_minuti", "Minuti per file"], ["max_job_giorno", "File al giorno"]].map(([nome, etichetta]) => {
    const input = el("input", { type: "number", min: 1, value: u[nome] ?? "", placeholder: "predef." });
    return { nome, input, label: el("label", {}, etichetta, input) };
  });
  const salva = (attiva, ...domanda) => azione("PUT", `/api/admin/utenti/${u.id}`,
    { attivo: attiva, ...Object.fromEntries(campi.map((c) => [c.nome, c.input.value])) }, ...domanda);
  const stesso = u.email === sessione.io.email;
  return el("li", {},
    el("div", { class: "corpo" }, el("p", { class: "titolo" }, u.nome || u.email),
      el("p", { class: "dettagli" }, el("b", {}, u.ruolo === "admin" ? "amministratore" : "utente"), u.attivo ? "" : ", disattivato", ` · ${u.email} · ${u.job_oggi} file nelle ultime 24 ore`),
      el("div", { class: "limiti" }, ...campi.map((c) => c.label))),
    el("div", { class: "azioni" }, bottone("Salva limiti", () => salva(u.attivo)),
      stesso ? null : u.attivo ? bottone("Disattiva", () => salva(false, `Disattivare ${u.email}?`, "Viene scollegato subito e non può più entrare.", "Disattiva"))
        : bottone("Riattiva", () => salva(true, `Riattivare ${u.email}?`, "Potrà entrare di nuovo con la sua password.", "Riattiva"))));
}

$("form-nuovo-invito").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  try {
    const invito = await api("POST", "/api/admin/inviti", { email: f.get("email"), ruolo: f.get("ruolo") });
    const link = `${location.origin}/#invito=${invito.token}`;
    $("link-invito").replaceChildren(
      el("p", {}, `Link per ${invito.email}: vale una volta sola e scade ${giorno(invito.scade_il)}. Mandalo tu, il servizio non invia email.`),
      el("code", {}, link),
      bottone("Copia il link", async () => {
        try { await navigator.clipboard.writeText(link); messaggio("Link copiato."); } catch { messaggio("Il browser non permette di copiare: selezionalo a mano."); }
      }));
    $("link-invito").hidden = false;
    ev.target.reset();
    aggiorna(false);
  } catch (e) { messaggio(e.message); }
});
