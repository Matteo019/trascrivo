// Lettura di un testo: tempi nel margine, ricerca, copia, correzione, progetto, scadenza.
// Il testo si sfoglia a pagine, due affiancate sugli schermi larghi. Mentre il worker lavora si allunga da solo.

import { $, api, attivo, chiedi, data, el, giorniRimasti, giorno, icona, messaggio, minuti, orario, parole, percento, semplice, sessione } from "./comune.js";
import { riempi } from "./progetti.js";
import { annulla } from "./coda.js";
import { creaOnde } from "./onde.js";
import { creaBarra } from "./pagine.js";
import { apriChat, chatAperta, chiudiChat } from "./chat.js";
import { inNodi } from "./markdown.js";
import { aggiornaRaccolta, conserva, elimina, mettiIn } from "./raccolta.js";
import { apriScarica } from "./scarica.js";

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
export async function apriLettura(id, cercate = "", cosa = "testo") {
  chiudiLettura();
  const questa = apertura;
  $("nota-testo").textContent = "Carico il testo…";
  let metadati, contenuto;
  try {
    const url = `/api/job/${encodeURIComponent(id)}`;
    [metadati, contenuto] = await Promise.all([api("GET", url), api("GET", `${url}/righe`)]);
  } catch (e) {
    if (questa === apertura) $("nota-testo").textContent = e.message === "Non trovato." ? "Questo testo non c'è più: è scaduto o è stato eliminato." : e.message;
    return;
  }
  if (questa !== apertura) return;              // nel frattempo si è andati altrove
  job = metadati;
  prendi(contenuto);
  scriviTestata();
  if (cosa === "riassunto" && conRiassunto()) { await guarda(cosa); return; }
  scriviTesto();
  if (cercate) { $("trova").value = cercate; cercaNelTesto(); }
  if (attivo(job)) timer = setTimeout(segui, 2000);
}

// --- riassunto ------------------------------------------------------------------------------

const conRiassunto = () => sessione.io?.agente && job?.stato === "completato" && job.sul_drive;
const IN_ARRIVO = ["da_fare", "in_corso"];
const SENZA = { da_fare: "Il riassunto arriva da solo tra poco.", in_corso: "Claude sta scrivendo il riassunto…",
  saltato: "Testo troppo corto per il riassunto automatico. Se lo vuoi lo stesso, premi Claude Code.",
  errore: "Il riassunto non è riuscito. Premi Claude Code per riprovare." };

async function guarda(cosa) {
  const questa = apertura;
  clearTimeout(timer);
  if (cosa === "riassunto") {
    try { riassunto = await api("GET", `/api/job/${job.id}/riassunto`); } catch (e) { if (questa === apertura) messaggio(e.message); return; }
    if (questa !== apertura || correggendo) return;
    if (!riassunto.testo && IN_ARRIVO.includes(riassunto.stato)) timer = setTimeout(() => { if (vede === "riassunto") guarda(cosa); }, 5000);
  }
  if (vede !== cosa) pagina = 0;
  vede = cosa;
  scriviTestata();
  scriviTesto();
  cercaNelTesto();
}
for (const b of $("vede").children) b.addEventListener("click", () => {
  if (chatAperta() && !$("pagina").offsetParent) chiudiChat();        // sul telefono la chat copre il testo
  guarda(b.dataset.vede);
});

$("claude").addEventListener("click", () => {
  if (chatAperta()) chiudiChat();
  else {
    // quando Claude riscrive il riassunto lo si vede subito
    apriChat(job.id, () => { guarda("riassunto"); aggiornaRaccolta(); });
    if (vede !== "riassunto") guarda("riassunto");
  }
  scriviTestata();
});
$("chiudi-chat").addEventListener("click", () => { chiudiChat(); scriviTestata(); $("claude").focus({ preventScroll: true }); });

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
  chiudiChat();
  for (const n of ["titolo", "dettagli", "nota-testo"]) $(n).textContent = "";
  $("testo").replaceChildren();
  $("custodia").close();
  pagina = 0;
  sfoglia();
  $("trova").value = "";
  cercaNelTesto();
  scriviTestata();
}

const LINGUE = { it: "Italiano", en: "Inglese", auto: "Lingua automatica" };

function scriviTestata() {
  const fatto = job?.stato === "completato", inCorso = job !== null && attivo(job);
  $("azioni-lettura").hidden = !fatto || correggendo;
  $("azioni-correzione").hidden = !correggendo;
  $("azioni-diretta").hidden = !inCorso;
  $("form-trova").hidden = job === null || correggendo;
  $("vede").hidden = !conRiassunto() || correggendo;
  for (const b of $("vede").children) b.setAttribute("aria-pressed", String(b.dataset.vede === vede));
  $("claude").hidden = !conRiassunto();
  $("claude").setAttribute("aria-pressed", String(chatAperta()));
  $("correggi").hidden = vede === "riassunto";
  $("copia").hidden = $("scarica").hidden = vede === "riassunto" && !riassunto?.testo;
  $("indietro").href = inCorso ? "#corso" : "#raccolta";
  $("titolo").parentElement.hidden = job === null;
  $("onde-lettura").hidden = job?.stato !== "in_elaborazione";
  if (!job) return;

  if (document.activeElement !== $("titolo")) $("titolo").textContent = job.titolo;
  $("dettagli").textContent = [data(job.creato_il), minuti(job.durata_s), LINGUE[job.lingua],
    fatto && (job.testo_scade_il ? giorniRimasti(job.testo_scade_il).testo : job.sul_drive ? "sul Drive" : "conservato"), fatto && parole(testoIntero().match(/\S+/g)?.length ?? 0)].filter(Boolean).join(" · ");
  $("nota-testo").textContent = job.stato === "in_coda" ? "In coda. Il testo compare qui mentre viene scritto."
    : inCorso ? `In ascolto: ${percento(job)}% di ${minuti(job.durata_s)}. Il testo compare qui man mano.`
    : vede === "riassunto" ? (riassunto.testo ? "" : SENZA[riassunto.stato] ?? "Non c'è ancora un riassunto. Premi Claude Code per farlo.")
    : job.stato === "errore" ? job.errore : job.stato === "annullato" ? "Trascrizione annullata."
    : righe.length ? "" : "Whisper non ha sentito nessuna voce in questo audio.";
  if (fatto) scriviCustodia();
}

// progetto e scadenza
function scriviCustodia() {
  riempi($("progetto-testo"), job.progetto_id ?? "");
  const giorni = sessione.io.conservazione_giorni, rimasti = job.testo_scade_il && giorniRimasti(job.testo_scade_il);
  $("scadenza").textContent = job.sul_drive ? "È un file del tuo Drive: resta lì finché non lo elimini." : !rimasti ? "Conservato: resta finché non lo elimini tu."
    : `Si cancella da solo ${giorno(job.testo_scade_il)}, tra ${rimasti.giorni > 1 ? `${rimasti.giorni} giorni` : "meno di un giorno"}.`;
  $("conserva").replaceChildren(icona(rimasti ? "chiuso" : "aperto"), rimasti ? "Conserva" : `Fai scadere tra ${giorni} giorni`);
  $("conserva").hidden = sessione.io.drive;
  $("prolunga").hidden = sessione.io.drive || !rimasti || rimasti.giorni >= giorni;
  $("prolunga").textContent = `Tieni altri ${giorni} giorni`;
}

// --- testo -----------------------------------------------------------------------------------

function scriviTesto() {
  $("testo").classList.toggle("correzione", correggendo);
  $("testo").classList.toggle("riassunto", vede === "riassunto");
  $("testo").replaceChildren(...(vede === "riassunto" ? inNodi(riassunto.testo) : []));
  if (vede === "testo") aggiungiRighe(0);
  sfoglia();
}

// --- pagine -------------------------------------------------------------------------------------

// Il testo è impaginato in colonne alte quanto lo schermo, una dopo l'altra verso destra: cambiare pagina è spostarle
let pagina = 0;
const barra = creaBarra((passo) => vaiA(pagina + passo));
document.querySelector(".barra-lettura").prepend(barra.nodo);

const passo = () => $("testo").clientWidth + (parseFloat(getComputedStyle($("testo")).columnGap) || 0);
const quante = () => Math.max(1, Math.ceil(($("testo").scrollWidth + passo() - $("testo").clientWidth) / passo() - 0.02));

// `cosa`: un elemento o un intervallo di testo
function paginaDi(cosa) {
  const r = cosa.getClientRects()[0];
  return r ? Math.max(0, Math.floor((r.left - $("testo").getBoundingClientRect().left + 2) / passo())) : 0;
}

function vaiA(n) {
  const totale = quante();
  pagina = Math.max(0, Math.min(n, totale - 1));
  $("testo").style.translate = `${-pagina * passo()}px 0`;
  barra.segna(pagina, totale);
}

function sfoglia() { if ($("testo").offsetParent) vaiA(pagina); }

// cambia lo spazio (telefono girato, tastiera aperta): si resta sulla riga in alto, o su quella che si corregge
let larga = 0, alta = 0;
new ResizeObserver(() => {
  const scritta = $("testo").contains(document.activeElement) ? document.activeElement : null;
  const { clientWidth: l, clientHeight: a } = $("pagina");
  if (l === larga && a === alta) return;
  const prima = scritta ?? inAlto;
  [larga, alta] = [l, a];
  if (l && a) vaiA(prima?.isConnected ? paginaDi(prima) : pagina);
}).observe($("pagina"));
let inAlto = null;             // la prima riga della pagina, segnata ogni volta che si gira
new MutationObserver(() => {
  inAlto = pagina ? [...$("testo").querySelectorAll("[data-riga]")].find((c) => paginaDi(c) >= pagina) ?? $("testo").lastElementChild : null;
}).observe($("testo"), { attributes: true, attributeFilter: ["style"] });

$("testo").addEventListener("focusin", (e) => vaiA(paginaDi(e.target)));
$("testo").addEventListener("input", () => {
  const dove = getSelection().rangeCount && getSelection().getRangeAt(0);
  vaiA(dove && dove.getClientRects().length ? paginaDi(dove) : pagina);
});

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
    const inFondo = pagina >= quante() - 1;
    const prima = righe.length;
    job = meta;
    righe.push(...nuovo.righe);
    if (nuovo.righe.length) aggiungiRighe(prima);
    scriviTestata();
    sfoglia();
    if ($("trova").value) cercaNelTesto();
    else if (inFondo && prima) vaiA(quante() - 1);
  }
  timer = setTimeout(segui, meta && !alLavoro ? 300 : 3000);       // finito proprio tra una richiesta e l'altra: si richiede subito
}

const testoIntero = () => vede === "riassunto" ? riassunto.testo : righe.reduce((t, r, i) => t + (i ? (r.capoverso ? "\n\n" : " ") : "") + r.testo, "");

$("copia").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(testoIntero());
    messaggio(vede === "riassunto" ? "Riassunto copiato." : "Testo copiato, senza i tempi.");
  } catch { messaggio("Il browser non permette di copiare: usa Scarica."); }
});
$("scarica").addEventListener("click", () => {
  if (vede === "testo") apriScarica(job);
  else el("a", { href: `/api/job/${job.id}/riassunto?scarica=true`, download: "" }).click();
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
  attuale = intervalli.findIndex((r) => paginaDi(r) >= pagina);
  if (attuale < 0) attuale = intervalli.length - 1;
  mostraTrovato(cercate.length > 1);
}

function mostraTrovato(cercando) {
  // evidenziati senza toccare il testo (CSS Custom Highlight)
  if (window.Highlight) {
    CSS.highlights.set("trovati", new Highlight(...intervalli));
    CSS.highlights.set("attuale", new Highlight(...intervalli.slice(attuale, attuale + 1)));
  }
  $("trovati").textContent = !cercando ? "" : intervalli.length ? `${attuale + 1} di ${intervalli.length}${intervalli.length < MASSIMI ? "" : "+"}` : "niente";
  $("trova-prima").hidden = $("trova-dopo").hidden = intervalli.length < 2;
  if (attuale < 0) return;
  vaiA(paginaDi(intervalli[attuale]));
}

function vaiAlTrovato(passo) {
  if (!intervalli.length) return;
  attuale = (attuale + passo + intervalli.length) % intervalli.length;
  mostraTrovato(true);
}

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

// riscrive il testo senza perdere il punto: si resta alla prima riga della pagina
function rifai(cambia) {
  const visibile = [...$("testo").querySelectorAll("[data-riga]")].find((c) => paginaDi(c) >= pagina);
  const riga = visibile?.dataset.riga;
  cambia();
  scriviTestata();
  scriviTesto();
  const dopo = $("testo").querySelector(`[data-riga="${riga}"]`);
  if (dopo && pagina) vaiA(paginaDi(dopo));
  return dopo;
}

function modo(correzione) {
  const dopo = rifai(() => { correggendo = correzione; });
  if (correzione) (dopo ?? $("testo").querySelector("[contenteditable]"))?.focus({ preventScroll: true });
  else $("correggi").focus({ preventScroll: true });
}

$("correggi").addEventListener("click", () => { $("trova").value = ""; cercaNelTesto(); modo(true); });

$("annulla-correzione").addEventListener("click", async () => {
  if (!correzioniAperte() || await chiedi("Lasciare le correzioni?", "Il testo torna com'era prima.", "Lasciale")) modo(false);
});

$("salva-correzione").addEventListener("click", salva);
async function salva() {
  $("salva-correzione").disabled = true;
  try {
    prendi(await api("PUT", `/api/job/${job.id}/testo`, { versione, ...corretto() }));
    modo(false);
    messaggio("Correzioni salvate.");
  } catch (e) { messaggio(e.message); }
  $("salva-correzione").disabled = false;
}

$("testo").addEventListener("keydown", (e) => {
  if (!correggendo) return;
  if (e.key === "Enter") {      // una riga per segmento: Invio passa alla prossima
    e.preventDefault();
    e.target.closest("p").nextElementSibling?.lastElementChild.focus({ preventScroll: true });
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
