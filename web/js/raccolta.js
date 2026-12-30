// La raccolta: tutti i testi finiti. Progetti, ricerca, ordine, conservazione e
// operazioni su più testi insieme.

import { $, api, chiedi, data, disegnaElenco, el, giorniRimasti, giorno, icona, messaggio, minuti, parole, peso, PUNTO, semplice, sessione, testiInTutto, tondo, zitto } from "./comune.js";
import { colore, creaProgetto, nomeProgetto, progetti } from "./progetti.js";
import { creaPagine } from "./pagine.js";
import { apriScarica, apriScaricaInsieme } from "./scarica.js";

const RIPENSAMENTO = 8000;         // tempo per annullare un'eliminazione
let testi = null;                  // null = non ancora arrivati dal server
let mostrato = null;               // progetto mostrato: "bacheche", "tutti", "nessuno" oppure un ID
let attesaRiassunti = 0;
let trovati = null;                // risultati della ricerca, ID -> pezzo di testo; null = nessuna ricerca
let freschi = new Set();           // appena arrivati
let cestino = null;                // { ids, timer }: eliminati, ma si può ancora tornare indietro
const scelti = new Set();
let ultimo = null;                 // ultima casella toccata, per scegliere una fila con Maiusc

export const titoloDi = (t) => t.titolo || "Senza titolo";
export const testo = (id) => testi?.find((t) => t.id === id);
// le parole cercate, per ritrovarle evidenziate aprendo un risultato
export const cercate = (id) => (trovati?.get(id) ? $("cerca").value.trim() : "");

// cambiando filtro, ordine o ricerca si riparte dall'alto
const daCapo = () => { for (const e of ["testi", "bacheche"]) $(e).parentElement.scrollTop = 0; };
creaPagine($("filtro-progetti"), () => [...$("filtro-progetti").children], { inRiga: true, scelta: () => $("filtro-progetti").querySelector("[aria-pressed=true]") });

// restituisce gli ID appena arrivati
export async function aggiornaRaccolta() {
  let nuovi;
  try { nuovi = await api("GET", "/api/testi"); } catch (e) { messaggio(e.message); return new Set(); }
  if (!sessione.io) return new Set();
  const arrivati = freschi = new Set(testi ? nuovi.map((t) => t.id).filter((id) => !testo(id)) : []);
  testi = nuovi;
  mostrato ??= sessione.io.drive && sessione.io.agente ? "bacheche" : "tutti";
  clearTimeout(attesaRiassunti);
  if (sessione.io.agente && testi.some(inArrivo)) attesaRiassunti = setTimeout(() => { if (!document.hidden && sessione.io) aggiornaRaccolta(); }, 15000);
  if (trovati) await cerca();
  else disegna();
  freschi = new Set();
  return arrivati;
}

// --- elenco -----------------------------------------------------------------------------------

const istante = (iso) => (iso ? Date.parse(iso) : Infinity);
const ORDINI = {
  recenti: (a, b) => istante(b.creato_il) - istante(a.creato_il),
  vecchi: (a, b) => istante(a.creato_il) - istante(b.creato_il),
  titolo: (a, b) => titoloDi(a).localeCompare(titoloDi(b), "it", { numeric: true }),
  durata: (a, b) => (b.durata_s ?? -1) - (a.durata_s ?? -1),
  parole: (a, b) => b.parole - a.parole,
  scadenza: (a, b) => (istante(a.testo_scade_il) - istante(b.testo_scade_il)) || 0,     // i conservati in fondo
};
$("ordina").value = localStorage.getItem("ordine") in ORDINI ? localStorage.getItem("ordine") : "recenti";
$("ordina").addEventListener("change", () => { localStorage.setItem("ordine", $("ordina").value); disegna(); daCapo(); });

const presenti = () => (testi ?? []).filter((t) => !cestino?.ids.includes(t.id));
const inArrivo = (t) => t.lavorazione === "da_fare" || t.lavorazione === "in_corso";
const aBacheche = () => mostrato === "bacheche" && !trovati;          // cercando si vede l'elenco
const inProgetto = (t, c) => c === "tutti" || c === "bacheche" || (t.progetto_id ?? "nessuno") === c;
const visibili = () => presenti().filter((t) => inProgetto(t, mostrato) && (!trovati || trovati.has(t.id))).sort(ORDINI[$("ordina").value]);

function disegna() {
  if (!testi) return;
  disegnaPillole();
  const righe = aBacheche() ? [] : visibili();
  disegnaBacheche();
  for (const id of scelti) if (!righe.some((t) => t.id === id)) scelti.delete(id);      // non si agisce su quello che non si vede
  disegnaElenco($("testi"), righe, (t) => [t, trovati?.get(t.id), $("cerca").value, colore(t.progetto_id), nomeProgetto(t.progetto_id)], riga);
  const somma = (campo) => righe.reduce((s, t) => s + t[campo], 0);
  $("conteggio").textContent = [testiInTutto(righe.length), parole(somma("parole")), peso(somma("dimensione"))].join(", ");
  $("riga-elenco").hidden = $("testi").parentElement.hidden = !righe.length;
  const vuota = !presenti().length;
  $("raccolta-vuota").hidden = !vuota;
  $("nessun-testo").hidden = vuota || righe.length > 0 || aBacheche();
  $("nessun-testo").textContent = trovati ? `Nessun testo con «${$("cerca").value.trim()}»${typeof mostrato !== "number" ? "" : " in questo progetto"}.` : "Il progetto non contiene testi.";
  for (const n of ["form-cerca", "filtro-progetti"]) $(n).hidden = vuota && !trovati;
  disegnaScelta();
}

function riga(t) {
  const nome = titoloDi(t), progetto = nomeProgetto(t.progetto_id), rimasti = t.testo_scade_il && giorniRimasti(t.testo_scade_il);
  const estratto = trovati?.get(t.id);
  const durata = minuti(t.durata_s).split(" ");
  const titolo = el("a", { class: "titolo", href: `#testo=${t.id}`, "data-azione": "apri" }, ...evidenzia(nome));
  const dettagli = el("p", { class: "dettagli" }, progetto && el("b", {}, progetto), progetto && PUNTO, data(t.creato_il),
    el("span", { class: "solo-stretto" }, PUNTO, durata.join("\u00a0"), PUNTO, parole(t.parole), PUNTO, peso(t.dimensione)), PUNTO,
    rimasti ? el("span", { class: rimasti.giorni <= 1 ? "urgente" : null, title: `Scade ${giorno(t.testo_scade_il)}` }, rimasti.testo) : t.sul_drive ? "sul Drive" : "conservato");
  return el("li", { class: `${colore(t.progetto_id)}${freschi.has(t.id) ? " fresco" : ""}` }, el("div", { class: "testo-riga" },
    el("label", { class: "scelta" }, el("input", { type: "checkbox", "aria-label": `Seleziona «${nome}»`, "data-azione": "scegli" })),
    el("div", { class: "corpo" }, titolo, dettagli, voceRiassunto(t),
      estratto && el("p", { class: "estratto" }, ...evidenzia(estratto))),
    el("p", { class: "misura" }, parole(t.parole), el("br"), peso(t.dimensione)),
    el("p", { class: "durata" }, durata[0], durata[1] && el("small", {}, durata[1])),
    el("div", { class: "azioni" },
      sessione.io.drive || sessione.io.lavoro ? null : el("button", { class: `conserva${rimasti ? "" : " si"}`, type: "button", "data-azione": "conserva", title: rimasti ? "Conserva senza scadenza" : `Ripristina scadenza: ${sessione.io.conservazione_giorni} giorni`,
        "aria-label": rimasti ? `Conserva «${nome}»` : `Conservato: ripristina la scadenza di «${nome}»`, onclick: () => conserva([t], Boolean(rimasti)) },
      icona("chiuso"), el("span", {}, rimasti ? "Conserva" : "Conservato")),
      tondo("scarica", `Scarica «${nome}»`, "scarica", () => apriScarica(t)),
      tondo("cestino", `Elimina «${nome}»`, "elimina", () => elimina([t])))));
}

function voceRiassunto(t) {
  if (!sessione.io.agente) return null;
  if (t.ha_riassunto) return el("a", { class: "del-riassunto", href: `#testo=${t.id}&vista=riassunto`, "data-azione": "riassunto" }, icona("raccolta"), "Riassunto");
  return inArrivo(t) ? el("p", { class: "dettagli" }, "Riassunto in elaborazione") : null;
}

// --- bacheche: una per argomento, con le trascrizioni e i riassunti ------------------------------------

const PER_BACHECA = 3;
function disegnaBacheche() {
  const si = aBacheche() && presenti().length > 0;
  $("bacheche").parentElement.hidden = !si;
  const suoi = (c) => presenti().filter((t) => inProgetto(t, c)).sort(ORDINI.recenti);
  const voci = !si ? [] : [...progetti.map((c) => ({ id: String(c.id), chi: c.id, nome: c.nome, testi: suoi(c.id) })),
    { id: "nessuno", chi: "nessuno", nome: "Senza progetto", testi: suoi("nessuno") }]
    .filter((v) => v.chi !== "nessuno" || v.testi.length)
    .sort((a, b) => Date.parse(b.testi[0]?.creato_il ?? 0) - Date.parse(a.testi[0]?.creato_il ?? 0));       // le vuote in fondo
  disegnaElenco($("bacheche"), voci, (v) => [v.nome, colore(v.chi), v.testi.map((t) => [t.id, t.titolo, t.ha_riassunto, inArrivo(t)])], bacheca);
}

function bacheca(v) {
  const apri = () => { mostrato = v.chi; disegna(); daCapo(); };
  const parte = (nome, lista, vista, senza) => el("section", {}, el("h3", {}, nome, " ", el("small", {}, String(lista.length))),
    lista.length ? el("ul", {}, ...lista.slice(0, PER_BACHECA).map((t) => el("li", {}, el("a", { href: `#testo=${t.id}${vista}` }, titoloDi(t)))))
      : el("p", {}, senza));
  const riassunti = v.testi.filter((t) => t.ha_riassunto);
  return el("li", { class: `bacheca pannello ${colore(v.chi)}` },
    el("h2", {}, el("button", { type: "button", "data-azione": "apri", onclick: apri }, el("span", {}, v.nome), icona("dopo"))),
    el("div", { class: "due-parti" }, parte("Trascrizioni", v.testi, "", "Nessuna trascrizione"),
      parte("Riassunti", riassunti, "&vista=riassunto", v.testi.some(inArrivo) ? "In elaborazione" : "Nessun riassunto")));
}

function evidenzia(t) {
  const parole_ = semplice($("cerca").value.trim());
  const i = trovati && parole_ ? semplice(t).indexOf(parole_) : -1;
  return i < 0 ? [t] : [t.slice(0, i), el("mark", {}, t.slice(i, i + parole_.length)), t.slice(i + parole_.length)];
}

// --- progetti e ricerca ---------------------------------------------------------------------------

function disegnaPillole() {
  if (typeof mostrato === "number" && !nomeProgetto(mostrato)) mostrato = "tutti";
  const quanti = (c) => presenti().filter((t) => inProgetto(t, c)).length;
  const voci = [...(sessione.io.drive && sessione.io.agente ? [["bacheche", "Bacheche"]] : []), ["tutti", "Tutti"], ...progetti.map((c) => [c.id, c.nome])];
  if (progetti.length && (quanti("nessuno") || mostrato === "nessuno")) voci.push(["nessuno", "Senza progetto"]);
  const firma = JSON.stringify([voci.map((v) => [...v, quanti(v[0])]), mostrato]);
  if ($("filtro-progetti").firma === firma) return;
  $("filtro-progetti").firma = firma;
  const fuoco = $("filtro-progetti").contains(document.activeElement);
  $("filtro-progetti").replaceChildren(...voci.map(([id, nome]) => el("button", { type: "button", "aria-pressed": String(id === mostrato), class: colore(id),
    onclick: () => { mostrato = id; disegna(); daCapo(); } },
    id === "tutti" || id === "bacheche" ? null : el("i"), nome, id === "bacheche" ? null : el("small", {}, String(quanti(id))))));
  if (fuoco) $("filtro-progetti").querySelector("[aria-pressed=true]").focus();
}

let attesa = 0, cercato = "";
async function cerca() {
  clearTimeout(attesa);
  const parole_ = $("cerca").value.trim();
  if (parole_.length < 2) {
    trovati = null;
  } else {
    let risultati;
    try { risultati = await api("POST", "/api/testi/cerca", { parole: parole_ }); } catch (e) { messaggio(e.message); return; }
    if ($("cerca").value.trim() !== parole_) return;        // nel frattempo si è scritto altro
    trovati = new Map(risultati.map((r) => [r.id, r.estratto]));
  }
  disegna();
  if (parole_ !== cercato) daCapo();
  cercato = parole_;
}
$("cerca").addEventListener("input", () => { clearTimeout(attesa); attesa = setTimeout(cerca, 250); });
$("form-cerca").addEventListener("submit", (ev) => { ev.preventDefault(); cerca(); });

// --- scelta di più testi --------------------------------------------------------------------------------

function disegnaScelta() {
  for (const li of $("testi").children) {
    const si = scelti.has(li.dataset.id);
    li.classList.toggle("scelto", si);
    li.querySelector("[data-azione=scegli]").checked = si;
  }
  const n = scelti.size, quante = $("testi").children.length;
  $("scegli-tutti").checked = n > 0 && n === quante;
  $("scegli-tutti").indeterminate = n > 0 && n < quante;
  $("quanti").textContent = String(n);
  $("scelti").textContent = n === 1 ? "scelto" : "scelti";
  $("quanti-voce").textContent = n === 1 ? "1 testo selezionato" : `${n} testi selezionati`;
  $("barra-scelta").hidden = n === 0;
  $("scelta-conserva").hidden = sessione.io.drive || sessione.io.lavoro;
  const conservati = n > 0 && sceltiOra().every((t) => !t.testo_scade_il);
  $("scelta-conserva").replaceChildren(icona(conservati ? "aperto" : "chiuso"), conservati ? "Ripristina scadenza" : "Conserva");
}

const sceltiOra = () => visibili().filter((t) => scelti.has(t.id));

function scegli(ids, si) {
  for (const id of ids) scelti[si ? "add" : "delete"](id);
  disegnaScelta();
}

$("testi").addEventListener("click", (e) => {
  if (e.target.dataset.azione !== "scegli") return;
  const righe = [...$("testi").children], qui = righe.indexOf(e.target.closest("li"));
  const da = e.shiftKey ? righe.findIndex((li) => li.dataset.id === ultimo) : -1;
  ultimo = righe[qui].dataset.id;
  scegli(righe.slice(da < 0 ? qui : Math.min(da, qui), Math.max(da, qui) + 1).map((li) => li.dataset.id), e.target.checked);
});
$("scegli-tutti").addEventListener("change", (e) => scegli(visibili().map((t) => t.id), e.target.checked));
$("scelta-niente").addEventListener("click", () => { scegli([...scelti], false); $("scegli-tutti").focus({ preventScroll: true }); });
$("scelta-sposta").addEventListener("click", () => sposta(sceltiOra()));
$("scelta-conserva").addEventListener("click", () => { const t = sceltiOra(); conserva(t, t.some((x) => x.testo_scade_il)); });
$("scelta-scarica").addEventListener("click", () => apriScaricaInsieme(sceltiOra()));
$("scelta-elimina").addEventListener("click", () => elimina(sceltiOra()));

document.addEventListener("keydown", (e) => {
  if ($("vista-raccolta").hidden || document.querySelector("dialog[open]")) return;
  if (e.target.matches("input:not([type=checkbox]), textarea, select, [contenteditable]")) return;
  if (e.key === "z" && (e.ctrlKey || e.metaKey) && cestino) { e.preventDefault(); ripesca(); }
  if (!scelti.size) return;
  if (e.key === "Escape") scegli([...scelti], false);
  if (e.key === "Delete") elimina(sceltiOra());
});

// --- operazioni, usate anche dalla pagina di lettura: true se sono andate --------------------------------------

async function prova(percorso, lista, corpo) {
  try {
    return await api("POST", `/api/testi/${percorso}`, { ids: lista.map((t) => t.id), ...corpo });
  } catch (e) {
    messaggio(e.message === "Non trovato." ? "Testi non più disponibili: scaduti o già eliminati." : e.message);
    aggiornaRaccolta();
    return null;
  }
}

export async function conserva(lista, sempre) {
  const cambiati = await prova("conserva", lista, { sempre });
  if (!cambiati) return false;
  for (const c of cambiati) for (const t of [testo(c.id), ...lista]) if (t?.id === c.id) t.testo_scade_il = c.testo_scade_il;
  disegna();
  const uno = cambiati.length === 1;
  messaggio(sempre ? (uno ? "Testo conservato senza scadenza." : `${testiInTutto(cambiati.length)} conservati senza scadenza.`)
    : `${uno ? "Scade" : "Scadono"} ${giorno(cambiati[0].testo_scade_il)}.`);
  return true;
}

export async function mettiIn(lista, progetto) {
  const spostati = await prova("sposta", lista, { progetto });
  if (!spostati) return false;
  for (const s of spostati) for (const t of [testo(s.id), ...lista]) if (t?.id === s.id) t.progetto_id = progetto;
  scelti.clear();
  disegna();
  const dove = progetto ? `in «${nomeProgetto(progetto)}»` : "in «Nessun progetto»";
  messaggio(spostati.length === 1 ? `Spostato ${dove}.` : `${testiInTutto(spostati.length)} spostati ${dove}.`);
  return true;
}

creaPagine($("sposta-dove"), () => [...$("sposta-dove").children], { quante: 5 });

function sposta(lista) {
  const vai = async (progetto) => { if (await mettiIn(lista, progetto)) $("dialogo-sposta").close(); };
  $("sposta-titolo").textContent = lista.length === 1 ? `Sposta «${titoloDi(lista[0])}»` : `Sposta ${testiInTutto(lista.length)}`;
  $("sposta-dove").replaceChildren(...[...progetti.map((c) => [c.id, c.nome]), [null, "Nessun progetto"]].map(([id, nome]) =>
    el("li", {}, el("button", { type: "button", class: colore(id), onclick: () => vai(id) }, el("i"), nome))));
  $("errore-sposta").textContent = "";
  $("form-sposta").reset();
  $("form-sposta").onsubmit = async (ev) => {
    ev.preventDefault();
    try { await vai((await creaProgetto(new FormData(ev.target).get("nome"))).id); } catch (e) { $("errore-sposta").textContent = e.message; }
  };
  $("dialogo-sposta").showModal();
}

// Dopo la conferma i testi spariscono dalla pagina; la richiesta al server parte dopo qualche secondo, o subito se
// si lascia la pagina.
export async function elimina(lista) {
  const uno = lista.length === 1;
  if (!await chiedi(uno ? `Eliminare «${titoloDi(lista[0])}»?` : `Eliminare ${testiInTutto(lista.length)}?`,
    sessione.io.drive ? `${uno ? "Il file verrà eliminato" : "I file verranno eliminati"} anche dal Drive${lista.some((t) => t.ha_riassunto) ? ", con il riassunto" : ""}. L'operazione è annullabile entro ${RIPENSAMENTO / 1000} secondi; in seguito il recupero è possibile dal cestino della libreria sul Drive.`
    : `${uno ? "Il testo verrà eliminato" : "I testi verranno eliminati"} dal server. L'operazione è annullabile entro ${RIPENSAMENTO / 1000} secondi; in seguito è definitiva.`, "Elimina")) return false;
  svuotaCestino();
  cestino = { ids: lista.map((t) => t.id), timer: setTimeout(svuotaCestino, RIPENSAMENTO) };
  disegna();
  messaggio(uno ? "Eliminato." : `${testiInTutto(lista.length)} eliminati.`, "Annulla", ripesca, RIPENSAMENTO);
  return true;
}

function ripesca() {
  clearTimeout(cestino?.timer);
  cestino = null;
  disegna();
  messaggio("Eliminazione annullata.");
}

export async function svuotaCestino() {
  if (!cestino) return;
  const { ids, timer } = cestino;
  clearTimeout(timer);
  zitto();
  cestino = null;
  testi &&= testi.filter((t) => !ids.includes(t.id));
  try { await api("POST", "/api/testi/elimina", { ids }, true); } catch (e) {
    if (e.message !== "Non trovato.") messaggio(`Eliminazione non riuscita. ${e.message}`);
    aggiornaRaccolta();
  }
}
addEventListener("pagehide", svuotaCestino);
document.addEventListener("visibilitychange", () => { if (document.hidden) svuotaCestino(); else if (testi && sessione.io) aggiornaRaccolta(); });

// se un progetto è stato eliminato i suoi testi ne sono usciti: lo sa il server
document.addEventListener("progetti", () => (testi?.some((t) => t.progetto_id && !nomeProgetto(t.progetto_id)) ? aggiornaRaccolta() : disegna()));
