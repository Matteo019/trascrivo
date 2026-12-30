// Lettura di un testo: tempi nel margine, ricerca, copia, correzione, progetto, scadenza.
// Il testo scorre; la chat e la correzione sono schermate a parte. Mentre il worker lavora si allunga da solo.

import { $, api, attivo, chiedi, data, el, giorniRimasti, giorno, icona, messaggio, minuti, orario, parole, percento, semplice, sessione } from "./comune.js";
import { riempi } from "./progetti.js";
import { annulla } from "./coda.js";
import { creaOnde } from "./onde.js";
import { apriChat, chatAperta, chiudiChat } from "./chat.js";
import { inNodi } from "./markdown.js";
import { aggiornaRaccolta, conserva, elimina, mettiIn } from "./raccolta.js";
import { apriScarica, apriScaricaRiassunto } from "./scarica.js";

creaOnde($("onde-lettura")).forza(0.7);
let job = null;                // metadati del testo aperto
let righe = [];                // [{inizio, testo, capoverso}], una per segmento
let versione = "";             // del testo aperto: se cambia altrove, il server non lascia sovrascriverlo
let correggendo = false;
let vede = "testo";            // oppure "riassunto"
let riassunto = null;          // { stato, versione, testo }
let apertura = 0, timer = 0;

// --- apertura ------------------------------------------------------------------------------

// `cercate`: parole da ritrovare evidenziate, se si arriva da una ricerca nella raccolta
// `cosa`: testo, riassunto o claude (la chat). Con il testo già aperto si cambia solo schermata
export async function apriLettura(id, cercate = "", cosa = "") {
  if (job?.id === id && !attivo(job) && !correggendo) {
    if (cosa !== "claude") lasciaChat();
    if (cosa === "claude" && conRiassunto()) apriClaude();
    else if (cosa === "riassunto" && conRiassunto()) await guarda(cosa);
    return;
  }
  chiudiLettura();
  const questa = apertura;
  $("nota-testo").textContent = "Caricamento in corso…";
  let metadati, contenuto;
  try {
    const url = `/api/job/${encodeURIComponent(id)}`;
    [metadati, contenuto] = await Promise.all([api("GET", url), api("GET", `${url}/righe`)]);
  } catch (e) {
    if (questa === apertura) $("nota-testo").textContent = e.message === "Non trovato." ? "Il testo non è più disponibile: è scaduto o è stato eliminato." : e.message;
    return;
  }
  if (questa !== apertura) return;              // nel frattempo si è andati altrove
  job = metadati;
  prendi(contenuto);
  scriviTestata();
  if (cosa === "claude" && conRiassunto()) { apriClaude(); return; }
  if (cosa === "riassunto" && conRiassunto()) { await guarda(cosa); return; }
  scriviTesto();
  if (cercate) { $("trova").value = cercate; cercaNelTesto(); }
  if (attivo(job)) timer = setTimeout(segui, 2000);
}

// --- riassunto ------------------------------------------------------------------------------

const conRiassunto = () => sessione.io?.agente && job?.stato === "completato" && (job.sul_drive || sessione.io.lavoro);
const IN_ARRIVO = ["da_fare", "in_corso"];
const SENZA = { da_fare: "Il riassunto sarà disponibile a breve.", in_corso: "Elaborazione del riassunto in corso…",
  saltato: "Testo troppo breve per il riassunto automatico. Per richiederlo, selezionare «Claude Code».",
  errore: "Elaborazione del riassunto non riuscita. Selezionare «Claude Code» per riprovare." };

async function guarda(cosa) {
  const questa = apertura;
  clearTimeout(timer);
  if (cosa === "riassunto") {
    try { riassunto = await api("GET", `/api/job/${job.id}/riassunto`); } catch (e) { if (questa === apertura) messaggio(e.message); return; }
    if (questa !== apertura || correggendo) return;
    if (!riassunto.testo && IN_ARRIVO.includes(riassunto.stato)) timer = setTimeout(() => { if (vede === "riassunto") guarda(cosa); }, 5000);
  }
  if (vede !== cosa) $("pagina").scrollTop = 0;
  vede = cosa;
  scriviTestata();
  scriviTesto();
  cercaNelTesto();
}
for (const b of $("vede").children) b.addEventListener("click", () => guarda(b.dataset.vede));

// La chat ha un indirizzo suo: il tasto indietro del telefono riporta al testo
let daQui = false;
$("claude").addEventListener("click", () => { daQui = true; location.hash = `#testo=${job.id}&vista=claude`; });
$("chiudi-chat").addEventListener("click", () => {
  if (daQui) history.back();
  else location.replace(`#testo=${job.id}&vista=riassunto`);
});

function apriClaude() {
  if (chatAperta()) return;
  $("vista-lettura").classList.add("in-chat");
  // quando Claude riscrive il riassunto, tornando al testo si vede quello nuovo
  apriChat(job.id, async () => {
    const id = job.id;
    guarda("riassunto");
    aggiornaRaccolta();
    try {                                  // con il riassunto può cambiare anche il titolo
      const nuovo = await api("GET", `/api/job/${id}`);
      if (job?.id === id) { job.titolo = nuovo.titolo; scriviTestata(); }
    } catch { /* resta quello di prima */ }
  });
  guarda("riassunto");
}

function lasciaChat() {
  daQui = false;
  if (!chatAperta()) return;
  chiudiChat();
  $("vista-lettura").classList.remove("in-chat");
}

function prendi(contenuto) {
  righe = contenuto.righe ?? [];
  versione = contenuto.versione;
}

export function chiudiLettura() {
  clearTimeout(timer);
  apertura += 1;
  job = null;
  prendi({});
  correggendo = false;
  vede = "testo";
  riassunto = null;
  lasciaChat();
  for (const n of ["titolo", "dettagli", "nota-testo"]) $(n).textContent = "";
  $("testo").replaceChildren();
  $("custodia").close();
  $("pagina").scrollTop = 0;
  chiudiRicerca();
  scriviTestata();
}

const LINGUE = { it: "Italiano", en: "Inglese", auto: "Lingua automatica" };

function scriviTestata() {
  const fatto = job?.stato === "completato", inCorso = job !== null && attivo(job);
  $("azioni-lettura").hidden = !fatto || correggendo;
  $("azioni-correzione").hidden = !correggendo;
  $("azioni-diretta").hidden = !inCorso;
  $("vista-lettura").querySelector(".lettura-testa").hidden = correggendo;
  $("testa-correzione").hidden = !correggendo;
  $("form-trova").hidden = $("apri-trova").hidden = job === null;
  $("vede").hidden = !conRiassunto();
  for (const b of $("vede").children) b.setAttribute("aria-pressed", String(b.dataset.vede === vede));
  $("claude").hidden = !conRiassunto();
  $("correggi").hidden = vede === "riassunto";
  $("copia").hidden = $("scarica").hidden = vede === "riassunto" && !riassunto?.testo;
  $("indietro").href = inCorso ? "#corso" : "#raccolta";
  $("titolo").parentElement.hidden = job === null;
  $("onde-lettura").hidden = job?.stato !== "in_elaborazione";
  if (!job) return;

  if (document.activeElement !== $("titolo")) $("titolo").textContent = job.titolo;
  $("dettagli").textContent = [data(job.creato_il), minuti(job.durata_s), LINGUE[job.lingua],
    fatto && (job.testo_scade_il ? giorniRimasti(job.testo_scade_il).testo : job.sul_drive ? "sul Drive" : "conservato"), fatto && parole(testoIntero().match(/\S+/g)?.length ?? 0)].filter(Boolean).join(" · ");
  $("nota-testo").textContent = job.stato === "in_coda" ? "In coda. Il testo sarà visualizzato durante l'elaborazione."
    : inCorso ? `Elaborazione in corso: ${percento(job)}% di ${minuti(job.durata_s)}. Il testo visualizzato è parziale.`
    : vede === "riassunto" ? (riassunto.testo ? "" : SENZA[riassunto.stato] ?? "Riassunto non disponibile. Selezionare «Claude Code» per generarlo.")
    : job.stato === "errore" ? job.errore : job.stato === "annullato" ? "Trascrizione annullata."
    : righe.length ? "" : "Nessuna voce rilevata nel file audio.";
  if (fatto) scriviCustodia();
}

// progetto e scadenza
function scriviCustodia() {
  riempi($("progetto-testo"), job.progetto_id ?? "");
  const giorni = sessione.io.conservazione_giorni, rimasti = job.testo_scade_il && giorniRimasti(job.testo_scade_il);
  $("scadenza").textContent = job.sul_drive ? "File salvato nel Drive personale fino alla sua eliminazione." : !rimasti ? "Conservato senza scadenza, fino alla sua eliminazione."
    : `Eliminazione automatica: ${giorno(job.testo_scade_il)}, tra ${rimasti.giorni > 1 ? `${rimasti.giorni} giorni` : "meno di un giorno"}.`;
  $("conserva").replaceChildren(icona(rimasti ? "chiuso" : "aperto"), rimasti ? "Conserva" : `Ripristina scadenza: ${giorni} giorni`);
  $("conserva").hidden = sessione.io.drive || sessione.io.lavoro;
  $("prolunga").hidden = sessione.io.drive || sessione.io.lavoro || !rimasti || rimasti.giorni >= giorni;
  $("prolunga").textContent = `Proroga di ${giorni} giorni`;
}

// --- testo -----------------------------------------------------------------------------------

function scriviTesto() {
  $("testo").classList.toggle("correzione", correggendo);
  $("testo").classList.toggle("riassunto", vede === "riassunto");
  $("testo").replaceChildren(...(vede === "riassunto" ? inNodi(riassunto.testo) : []));
  if (vede === "testo") aggiungiRighe(0);
}

// --- punto di lettura ---------------------------------------------------------------------------

// `cosa`: un elemento o un intervallo di testo. Quanto sta sotto il bordo alto dello spazio che scorre
const sotto = (cosa) => (cosa.getClientRects()[0]?.top ?? 0) - $("pagina").getBoundingClientRect().top;
const primaVisibile = () => [...$("testo").querySelectorAll("[data-riga]")].find((c) => sotto(c) >= 0) ?? null;

function porta(cosa) {
  const dove = sotto(cosa), alto = $("pagina").clientHeight;
  if (dove < 10 || dove > alto - 60) $("pagina").scrollTop += dove - alto / 4;
}

// cambia lo spazio (telefono girato, tastiera aperta): si resta sulla riga in alto, o su quella che si corregge
let larga = 0, alta = 0, inAlto = null, segnala = 0;
$("pagina").addEventListener("scroll", () => {
  clearTimeout(segnala);
  segnala = setTimeout(() => { inAlto = $("pagina").scrollTop > 0 ? primaVisibile() : null; }, 150);
});
new ResizeObserver(() => {
  const scritta = $("testo").contains(document.activeElement) ? document.activeElement : null;
  const { clientWidth: l, clientHeight: a } = $("pagina");
  if (l === larga && a === alta) return;
  const girato = l !== larga;
  [larga, alta] = [l, a];
  if (!l || !a) return;
  if (scritta) porta(scritta);
  else if (girato && inAlto?.isConnected) $("pagina").scrollTop += sotto(inAlto);
}).observe($("pagina"));

// un paragrafo ha l'ora nel margine e una <span> per segmento: i tempi restano agganciati anche dentro la frase
function aggiungiRighe(da) {
  righe.slice(da).forEach((r, n) => {
    const i = da + n;
    if (correggendo || r.capoverso || !$("testo").lastElementChild) {
      $("testo").append(el("p", {}, el("time", {}, r.inizio === null ? "" : orario(r.inizio)), el("span", { class: "corpo" })));
    }
    const corpo = $("testo").lastElementChild.lastElementChild;
    if (!correggendo) corpo.append(el("span", { "data-riga": i, class: da ? "fresca" : null }, `${r.testo} `));
    else {
      corpo.replaceWith(el("span", { class: "corpo", "data-riga": i, contenteditable: SOLO_TESTO, role: "textbox",
        "aria-multiline": "true", "aria-label": r.inizio === null ? `Riga ${i + 1}` : `Testo a ${orario(r.inizio)}` }, r.testo));
    }
  });
}

// chiede solo le righe nuove; alla fine il server le manda tutte, perché il testo finale può averne qualcuna in più
async function segui() {
  const questa = apertura, url = `/api/job/${job.id}`;
  let nuovo, meta;
  try {
    [meta, nuovo] = await Promise.all([api("GET", url), api("GET", `${url}/righe?da=${righe.length}`)]);
  } catch (e) {
    if (e.message === "Non trovato.") meta = { stato: "sparito" };       // altri errori: si riprova al giro dopo
  }
  if (questa !== apertura) return;
  if (meta?.stato === "completato" && nuovo.stato === "completato") {
    rifai(() => { job = meta; prendi(nuovo); });
    if ($("trova").value) cercaNelTesto();
    return;
  }
  if (meta && !attivo(meta) && meta.stato !== "completato") { apriLettura(job.id, $("trova").value); return; }      // errore, annullata, sparita
  const alLavoro = meta && attivo(meta) && attivo(nuovo);
  if (alLavoro) {
    const p = $("pagina"), inFondo = p.scrollTop + p.clientHeight >= p.scrollHeight - 60;
    const prima = righe.length;
    job = meta;
    righe.push(...nuovo.righe);
    if (nuovo.righe.length) aggiungiRighe(prima);
    scriviTestata();
    if ($("trova").value) cercaNelTesto();
    else if (inFondo && prima) p.scrollTop = p.scrollHeight;
  }
  timer = setTimeout(segui, meta && !alLavoro ? 300 : 3000);       // finito proprio tra una richiesta e l'altra: si richiede subito
}

const testoIntero = () => vede === "riassunto" ? riassunto.testo : righe.reduce((t, r, i) => t + (i ? (r.capoverso ? "\n\n" : " ") : "") + r.testo, "");

$("copia").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(testoIntero());
    messaggio(vede === "riassunto" ? "Riassunto copiato." : "Testo copiato senza riferimenti temporali.");
  } catch { messaggio("Copia non consentita dal browser: utilizzare «Scarica»."); }
});
$("scarica").addEventListener("click", () => {
  if (vede === "testo") apriScarica(job);
  else apriScaricaRiassunto(job);
});

// --- ricerca nel testo -------------------------------------------------------------------------

const MASSIMI = 5000;                  // evidenziarne di più rallenta e non serve a nessuno
let intervalli = [], attuale = -1;

function cercaNelTesto() {
  const cercate = semplice($("trova").value.trim());
  intervalli = [];
  for (const corpo of cercate.length > 1 ? $("testo").querySelectorAll(".corpo") : []) {
    // tutto il paragrafo di fila: una frase può stare a cavallo di due segmenti
    const nodi = [...corpo.childNodes].map((s) => s.firstChild ?? s);
    const inizi = [];
    const tutto = semplice(nodi.reduce((t, n) => { inizi.push(t.length); return t + n.data; }, ""));
    const punto = (p) => { const k = inizi.findLastIndex((x) => x <= p); return [nodi[k], p - inizi[k]]; };
    for (let i = tutto.indexOf(cercate); i >= 0 && intervalli.length < MASSIMI; i = tutto.indexOf(cercate, i + cercate.length)) {
      const r = new Range();
      r.setStart(...punto(i));
      const [nodo, fino] = punto(i + cercate.length - 1);
      r.setEnd(nodo, fino + 1);
      intervalli.push(r);
    }
  }
  attuale = intervalli.findIndex((r) => sotto(r) >= 0);
  if (attuale < 0) attuale = intervalli.length - 1;
  mostraTrovato(cercate.length > 1);
}

function mostraTrovato(cercando) {
  // evidenziati senza toccare il testo (CSS Custom Highlight)
  if (window.Highlight) {
    CSS.highlights.set("trovati", new Highlight(...intervalli));
    CSS.highlights.set("attuale", new Highlight(...intervalli.slice(attuale, attuale + 1)));
  }
  $("trovati").textContent = !cercando ? "" : intervalli.length ? `${attuale + 1} di ${intervalli.length}${intervalli.length < MASSIMI ? "" : "+"}` : "nessuno";
  $("trova-prima").hidden = $("trova-dopo").hidden = intervalli.length < 2;
  if (attuale < 0) return;
  porta(intervalli[attuale]);
}

function vaiAlTrovato(passo) {
  if (!intervalli.length) return;
  attuale = (attuale + passo + intervalli.length) % intervalli.length;
  mostraTrovato(true);
}

// sul telefono la ricerca prende il posto della testata; sugli schermi larghi c'è sempre
function chiudiRicerca() {
  $("vista-lettura").classList.remove("in-ricerca");
  $("trova").value = "";
  cercaNelTesto();
}
$("apri-trova").addEventListener("click", () => { $("vista-lettura").classList.add("in-ricerca"); $("trova").focus(); });
$("chiudi-trova").addEventListener("click", chiudiRicerca);

$("trova").addEventListener("input", cercaNelTesto);
$("form-trova").addEventListener("submit", (ev) => { ev.preventDefault(); vaiAlTrovato(1); });
$("trova-prima").addEventListener("click", () => vaiAlTrovato(-1));
$("trova-dopo").addEventListener("click", () => vaiAlTrovato(1));

// --- correzione -----------------------------------------------------------------------------------

const prova = document.createElement("p");
prova.setAttribute("contenteditable", "plaintext-only");
const SOLO_TESTO = prova.contentEditable === "plaintext-only" ? "plaintext-only" : "true";

// una riga per segmento
const corretto = () => ({ righe: [...$("testo").querySelectorAll("[contenteditable]")].map((c) => c.textContent) });

export function correzioniAperte() {
  if (!correggendo) return false;
  return corretto().righe.some((t, i) => t !== righe[i].testo);
}

// riscrive il testo senza perdere il punto: la prima riga che si vede resta dov'era
function rifai(cambia) {
  const visibile = primaVisibile(), riga = visibile?.dataset.riga, dove = visibile ? sotto(visibile) : 0, inizio = $("pagina").scrollTop === 0;
  cambia();
  scriviTestata();
  scriviTesto();
  const dopo = $("testo").querySelector(`[data-riga="${riga}"]`);
  if (inizio) $("pagina").scrollTop = 0;
  else if (dopo) $("pagina").scrollTop += sotto(dopo) - dove;
  return dopo;
}

function modo(correzione) {
  const dopo = rifai(() => { correggendo = correzione; });
  if (correzione) (dopo ?? $("testo").querySelector("[contenteditable]"))?.focus({ preventScroll: true });
  else $("correggi").focus({ preventScroll: true });
}

$("correggi").addEventListener("click", () => { chiudiRicerca(); modo(true); });

$("annulla-correzione").addEventListener("click", async () => {
  if (!correzioniAperte() || await chiedi("Abbandonare le modifiche?", "Il testo tornerà alla versione precedente.", "Abbandona")) modo(false);
});

$("salva-correzione").addEventListener("click", salva);
async function salva() {
  $("salva-correzione").disabled = true;
  try {
    prendi(await api("PUT", `/api/job/${job.id}/testo`, { versione, ...corretto() }));
    modo(false);
    messaggio("Modifiche salvate.");
  } catch (e) { messaggio(e.message); }
  $("salva-correzione").disabled = false;
}

$("testo").addEventListener("keydown", (e) => {
  if (!correggendo) return;
  if (e.key === "Enter") {      // una riga per segmento: Invio passa alla prossima
    e.preventDefault();
    const prossima = e.target.closest("p").nextElementSibling?.lastElementChild;
    prossima?.focus({ preventScroll: true });
    if (prossima) porta(prossima);
  } else if (e.key === "s" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    salva();
  }
});

// --- titolo, progetto, scadenza, eliminazione ----------------------------------------------------------

$("altro").addEventListener("click", () => $("custodia").showModal());
$("titolo").contentEditable = SOLO_TESTO;
$("titolo").addEventListener("keydown", (e) => {
  if (e.key === "Escape") $("titolo").textContent = job.titolo;
  if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); $("titolo").blur(); }
});
$("titolo").addEventListener("blur", async () => {
  if (!job) return;
  const titolo = $("titolo").textContent.replace(/\s+/g, " ").trim();
  if (titolo === job.titolo) { $("titolo").textContent = titolo; return; }
  try {
    job.titolo = (await api("PUT", `/api/job/${job.id}/titolo`, { titolo })).titolo;
    messaggio("Titolo salvato.");
    aggiornaRaccolta();
  } catch (e) { messaggio(e.message); }
  scriviTestata();
});

$("progetto-testo").addEventListener("change", async (e) => { await mettiIn([job], Number(e.target.value) || null); scriviTestata(); });
$("conserva").addEventListener("click", async () => { await conserva([job], Boolean(job.testo_scade_il)); scriviTestata(); });
$("prolunga").addEventListener("click", async () => { await conserva([job], false); scriviTestata(); });
$("elimina").addEventListener("click", async () => { if (await elimina([job])) location.hash = "#raccolta"; });
$("annulla-lavoro").addEventListener("click", async () => { if (await annulla(job)) location.hash = "#corso"; });
