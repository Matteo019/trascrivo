// Lettura di un testo: tempi nel margine, ricerca, copia, correzione, cartella, scadenza.
// Mentre il worker lavora la pagina si allunga da sola con le righe già salvate.

import { $, api, attivo, chiedi, data, el, giorniRimasti, giorno, icona, messaggio, minuti, orario, parole, percento, semplice, sessione } from "./comune.js";
import { colore, riempi } from "./cartelle.js";
import { creaCassetta } from "./cassetta.js";
import { annulla } from "./coda.js";
import { aggiornaRaccolta, conserva, elimina, mettiIn, titoloDi } from "./raccolta.js";
import { apriScarica } from "./scarica.js";

const cassetta = creaCassetta($("cassetta-lettura"));
cassetta.lato("");
let job = null;                // metadati del testo aperto
let righe = [];                // [{inizio, testo, capoverso}], una per segmento
let intero = null;             // al posto delle righe, un testo importato senza tempi
let versione = "";             // del testo aperto: se cambia altrove, il server non lascia sovrascriverlo
let correggendo = false;
let apertura = 0, timer = 0;

// --- apertura ------------------------------------------------------------------------------

// `cercate`: parole da ritrovare evidenziate, se si arriva da una ricerca nella raccolta
export async function apriLettura(id, cercate = "") {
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
  scriviTesto();
  if (cercate) { $("trova").value = cercate; cercaNelTesto(); }
  if (attivo(job)) timer = setTimeout(segui, 2000);
}

function prendi(contenuto) {
  righe = contenuto.righe ?? [];
  intero = contenuto.testo ?? null;
  versione = contenuto.versione;
}

export function chiudiLettura() {
  clearTimeout(timer);
  apertura += 1;
  job = null;
  prendi({});
  correggendo = false;
  for (const n of ["titolo", "dettagli", "nota-testo", "etichetta-titolo", "etichetta-data"]) $(n).textContent = "";
  $("testo").replaceChildren();
  $("trova").value = "";
  cercaNelTesto();
  cassetta.gira(0);
  scriviTestata();
}

const LINGUE = { it: "Italiano", en: "Inglese", auto: "Lingua automatica" };

function scriviTestata() {
  const fatto = job?.stato === "completato", inCorso = job !== null && attivo(job);
  $("azioni-lettura").hidden = !fatto || correggendo;
  $("azioni-correzione").hidden = !correggendo;
  $("azioni-diretta").hidden = !inCorso;
  $("form-trova").hidden = job === null || correggendo;
  $("custodia").hidden = !fatto;
  $("titolo").parentElement.hidden = job === null;
  $("cassetta-lettura").className = `cassetta ${colore(job?.progetto_id)}`;
  if (!job) return;

  if (document.activeElement !== $("titolo")) $("titolo").textContent = job.titolo;
  $("etichetta-titolo").textContent = titoloDi(job);
  $("etichetta-data").textContent = new Date(job.creato_il).toLocaleDateString("it-IT", { day: "numeric", month: "long", year: "numeric" });
  $("dettagli").textContent = [data(job.creato_il), job.importato ? "importato da un .txt" : minuti(job.durata_s), LINGUE[job.lingua],
    fatto && parole(testoIntero().match(/\S+/g)?.length ?? 0)].filter(Boolean).join(" · ");
  $("nota-testo").textContent = job.stato === "in_coda" ? "In coda. Il testo compare qui mentre viene scritto."
    : inCorso ? `In ascolto: ${percento(job)}% di ${minuti(job.durata_s)}. Il testo compare qui man mano.`
    : job.stato === "errore" ? job.errore : job.stato === "annullato" ? "Trascrizione annullata."
    : righe.length || intero !== null ? "" : "Whisper non ha sentito nessuna voce in questo audio.";
  cassetta.gira(job.stato === "in_elaborazione" ? 1.5 : 0);
  cassetta.nastro(inCorso ? percento(job) / 100 : 0.15);
  if (fatto) scriviCustodia();
}

// cartella e scadenza
function scriviCustodia() {
  riempi($("cartella-testo"), job.progetto_id ?? "");
  const giorni = sessione.io.conservazione_giorni, rimasti = job.testo_scade_il && giorniRimasti(job.testo_scade_il);
  $("scadenza").textContent = !rimasti ? "Conservato: resta finché non lo elimini tu."
    : `Si cancella da solo ${giorno(job.testo_scade_il)}, tra ${rimasti.giorni > 1 ? `${rimasti.giorni} giorni` : "meno di un giorno"}.`;
  $("conserva").replaceChildren(icona(rimasti ? "chiuso" : "aperto"), rimasti ? "Conserva" : `Fai scadere tra ${giorni} giorni`);
  $("prolunga").hidden = !rimasti || rimasti.giorni >= giorni;
  $("prolunga").textContent = `Tieni altri ${giorni} giorni`;
}

// --- testo -----------------------------------------------------------------------------------

function scriviTesto() {
  $("testo").classList.toggle("correzione", correggendo);
  $("testo").classList.toggle("senza-tempi", intero !== null);
  $("testo").replaceChildren();
  if (intero === null) aggiungiRighe(0);
  else if (correggendo) {
    const area = el("textarea", { "aria-label": "Testo", oninput: () => allarga(area) });
    area.value = intero;
    $("testo").append(area);
    allarga(area);
  } else {
    $("testo").append(...intero.split(/\n[^\S\n]*(?:\n[^\S\n]*)+/).filter((p) => p.trim()).map((p) => el("p", { class: "corpo" }, p)));
  }
}

// alta quanto il testo che contiene, dove il CSS da solo non sa farlo
function allarga(area) {
  if (CSS.supports("field-sizing: content")) return;
  const punto = scrollY;
  area.style.height = "auto";
  area.style.height = `${area.scrollHeight}px`;
  scrollTo(0, punto);
}

// un paragrafo ha l'ora nel margine e una <span> per segmento: i tempi restano agganciati anche dentro la frase
function aggiungiRighe(da) {
  righe.slice(da).forEach((r, n) => {
    const i = da + n;
    if (correggendo || r.capoverso || !$("testo").lastElementChild) {
      $("testo").append(el("p", {}, el("time", {}, orario(r.inizio)), el("span", { class: "corpo" })));
    }
    const corpo = $("testo").lastElementChild.lastElementChild;
    if (!correggendo) corpo.append(el("span", { "data-riga": i, class: da ? "fresca" : null }, `${r.testo} `));
    else {
      corpo.replaceWith(el("span", { class: "corpo", "data-riga": i, contenteditable: SOLO_TESTO, role: "textbox",
        "aria-multiline": "true", "aria-label": `Testo a ${orario(r.inizio)}` }, r.testo));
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
    const inFondo = innerHeight + scrollY > document.documentElement.scrollHeight - 160;
    const prima = righe.length;
    job = meta;
    righe.push(...nuovo.righe);
    if (nuovo.righe.length) aggiungiRighe(prima);
    if ($("trova").value) cercaNelTesto();
    scriviTestata();
    if (inFondo && prima) scrollTo({ top: document.documentElement.scrollHeight, behavior: "smooth" });
  }
  timer = setTimeout(segui, meta && !alLavoro ? 300 : 3000);       // finito proprio tra una richiesta e l'altra: si richiede subito
}

const testoIntero = () => intero ?? righe.reduce((t, r, i) => t + (i ? (r.capoverso ? "\n\n" : " ") : "") + r.testo, "");

$("copia").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(testoIntero());
    messaggio(intero === null ? "Testo copiato, senza i tempi." : "Testo copiato.");
  } catch { messaggio("Il browser non permette di copiare: usa Scarica."); }
});
$("scarica").addEventListener("click", () => apriScarica(job, intero === null));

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
  attuale = intervalli.findIndex((r) => r.getBoundingClientRect().top > 0);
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
  const r = intervalli[attuale].getBoundingClientRect();
  if (r.top < 140 || r.bottom > innerHeight - 140) scrollBy({ top: r.top - innerHeight / 3 });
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

// con i tempi una riga per segmento, altrimenti il testo intero
const corretto = () => (intero === null ? { righe: [...$("testo").querySelectorAll("[contenteditable]")].map((c) => c.textContent) }
  : { testo: $("testo").firstElementChild.value });

export function correzioniAperte() {
  if (!correggendo) return false;
  const c = corretto();
  return c.righe ? c.righe.some((t, i) => t !== righe[i].testo) : c.testo !== intero;
}

// riscrive il testo senza perdere il punto: la prima riga visibile resta dov'era
function rifai(cambia) {
  const visibile = [...$("testo").querySelectorAll("[data-riga]")].find((c) => c.getBoundingClientRect().bottom > 90);
  const riga = visibile?.dataset.riga, prima = visibile?.getBoundingClientRect().top;
  cambia();
  scriviTestata();
  scriviTesto();
  const dopo = $("testo").querySelector(`[data-riga="${riga}"]`);
  if (dopo && scrollY > 0) scrollBy({ top: dopo.getBoundingClientRect().top - prima, behavior: "instant" });
  return dopo;
}

function modo(correzione) {
  const dopo = rifai(() => { correggendo = correzione; });
  if (correzione) (dopo ?? $("testo").querySelector("[contenteditable], textarea"))?.focus({ preventScroll: true });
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
  if (e.key === "Enter" && intero === null) {      // una riga per segmento: Invio passa alla prossima
    e.preventDefault();
    e.target.closest("p").nextElementSibling?.lastElementChild.focus();
  } else if (e.key === "s" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    salva();
  }
});

// --- titolo, cartella, scadenza, eliminazione ----------------------------------------------------------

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

$("cartella-testo").addEventListener("change", async (e) => { await mettiIn([job], Number(e.target.value) || null); scriviTestata(); });
$("conserva").addEventListener("click", async () => { await conserva([job], Boolean(job.testo_scade_il)); scriviTestata(); });
$("prolunga").addEventListener("click", async () => { await conserva([job], false); scriviTestata(); });
$("elimina").addEventListener("click", async () => { if (await elimina([job])) location.hash = ""; });
$("annulla-lavoro").addEventListener("click", async () => { if (await annulla(job)) location.hash = ""; });
