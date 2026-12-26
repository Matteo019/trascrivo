// I lavori in corso: in coda, in ascolto, non riusciti. Quando uno finisce passa nella raccolta.

import { $, api, attivo, chiedi, data, disegnaElenco, el, messaggio, minuti, percento, PUNTO, sessione, tondo } from "./comune.js";
import { avvisaFine } from "./avvisi.js";
import { colore, nomeProgetto } from "./progetti.js";
import { salta } from "./moto.js";
import { creaPagine } from "./pagine.js";
import { aggiornaRaccolta, titoloDi } from "./raccolta.js";

let lavori = [];
let timer = 0;
creaPagine($("job").parentElement, () => [...$("caricamenti").children, ...$("job").children]);

export async function aggiornaCoda() {
  clearTimeout(timer);
  let nuovi;
  try { nuovi = await api("GET", "/api/job"); } catch { /* si riprova al giro dopo */ }
  if (!sessione.io) return;
  if (nuovi) {
    const aperti = lavori.filter(attivo);
    lavori = nuovi;
    disegna();
    await finiti(aperti.filter((j) => !nuovi.some((n) => n.id === j.id && n.stato !== "errore")));
  }
  timer = setTimeout(aggiornaCoda, lavori.some(attivo) ? 3000 : 30000);
}

// quelli che erano in corso e non ci sono più: riusciti, falliti oppure annullati da un'altra pagina
async function finiti(usciti) {
  if (!usciti.length) return;
  const pronti = await aggiornaRaccolta();
  const falliti = usciti.filter((j) => lavori.some((n) => n.id === j.id));
  const riusciti = usciti.filter((j) => pronti.has(j.id));
  avvisaFine(riusciti.length, falliti.length, riusciti.length === 1 ? () => { location.hash = `#testo=${riusciti[0].id}`; } : null);
}

function disegna() {
  disegnaElenco($("job"), lavori, (j) => [j, colore(j.progetto_id), nomeProgetto(j.progetto_id)], riga);
  const quanti = lavori.filter(attivo).length + $("caricamenti").children.length, niente = !lavori.length && !$("caricamenti").children.length;
  if (quanti && $("quanti-corso").textContent !== String(quanti)) salta($("quanti-corso"));
  $("quanti-corso").textContent = String(quanti);
  $("quanti-corso").hidden = !quanti;
  $("niente-corso").hidden = !niente;
  $("job").parentElement.hidden = niente;
}
new MutationObserver(disegna).observe($("caricamenti"), { childList: true });

function riga(j) {
  const nome = titoloDi(j), perc = percento(j);
  const titolo = attivo(j) ? el("a", { class: "titolo", href: `#testo=${j.id}`, "data-azione": "apri" }, nome) : el("span", { class: "titolo" }, nome);
  const stato = {
    in_coda: () => el("b", {}, j.davanti ? `in coda, ${j.davanti} prima di te` : "in coda, è il prossimo"),
    in_elaborazione: () => el("b", {}, "in ascolto, il testo compare man mano"),
    errore: () => el("span", { class: "urgente" }, j.errore || "non riuscita"),
    annullato: () => "annullata",
  }[j.stato]();
  const [numero, unita] = j.stato === "in_elaborazione" ? [perc, "%"] : minuti(j.durata_s).split(" ");
  const progetto = nomeProgetto(j.progetto_id);
  const li = el("li", { class: colore(j.progetto_id) },
    el("div", { class: "corpo" }, titolo, el("p", { class: "dettagli" }, progetto && el("b", {}, progetto), progetto && PUNTO,
      data(j.creato_il), el("span", { class: "solo-stretto" }, PUNTO, `${numero}\u00a0${unita}`), PUNTO, stato)),
    el("p", { class: "durata" }, String(numero), el("small", {}, unita)),
    el("div", { class: "azioni" }, attivo(j) ? tondo("chiudi", `Annulla «${nome}»`, "togli", () => annulla(j))
      : tondo("chiudi", `Togli «${nome}»`, "togli", () => togli(j))));
  if (j.stato === "in_elaborazione") {
    const barra = el("i");
    barra.style.width = `${perc}%`;             // proprietà, non attributo: la CSP non ammette stili nell'HTML
    li.append(el("div", { class: "avanzamento" }, barra));
  }
  return li;
}

// true se è andata: la usa anche la pagina di lettura
export async function annulla(j) {
  if (!await chiedi(`Annullare «${titoloDi(j)}»?`, "L'audio viene cancellato e la trascrizione si ferma.", "Ferma la trascrizione")) return false;
  return togli(j, true);
}

async function togli(j, ferma) {
  try {
    if (ferma) await api("POST", `/api/job/${j.id}/annulla`);
    await api("DELETE", `/api/job/${j.id}`);                      // non c'è più niente da tenere: via anche il titolo
  } catch (e) { messaggio(e.message); }
  lavori = lavori.filter((x) => x.id !== j.id);                   // l'ha tolto l'utente: non è «finito»
  await aggiornaCoda();
  return !lavori.some((x) => x.id === j.id);
}

document.addEventListener("caricato", aggiornaCoda);
document.addEventListener("progetti", disegna);
