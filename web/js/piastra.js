// La piastra: registra dal microfono o prende i file, e li carica uno alla volta. Da qui passano anche i .txt da
// mettere nella raccolta.

import { $, el, icona, messaggio, orario, sessione, testiInTutto } from "./comune.js";
import { creaCassetta } from "./cassetta.js";
import { colore } from "./cartelle.js";
import { aggiornaRaccolta, cartellaMostrata } from "./raccolta.js";

const cassetta = creaCassetta($("cassetta-piastra"));
cassetta.lato("");

// --- coda di caricamento ---------------------------------------------------------------

const coda = [];               // un file alla volta: la banda di casa è una sola
const AUDIO = /\.(opus|ogg|oga|mp3|wav|m4a|mp4|webm)$/i;
let importati = 0;             // .txt arrivati dall'ultimo messaggio

export const caricamentiAperti = () => coda.some((v) => !v.definitivo);

const titoloDaNome = (nome) => nome.replace(/\.[^.]{1,5}$/, "").replace(/[_\s]+/g, " ").trim();

function titoloScritto() {
  const titolo = $("titolo-nuovo").value.trim();
  $("titolo-nuovo").value = "";
  return titolo;
}

export function accoda(file, titolo) {
  const testo = file.type === "text/plain" || /\.txt$/i.test(file.name);
  const v = { file, titolo, testo, stato: "attesa", registrazione: file.name === "",
    cartella: testo ? cartellaMostrata() : Number($("cartella").value) || null, lingua: document.querySelector("[name=lingua]:checked").value };
  const limiti = sessione.io?.limiti, massimo = testo ? limiti?.max_mb_testo : limiti?.max_mb;     // a sessione scaduta controlla il server
  if (!testo && !v.registrazione && !file.type.startsWith("audio/") && !AUDIO.test(file.name)) {
    rifiuta(v, "Non è un audio né un .txt. Vanno bene opus, ogg, mp3, wav, m4a, webm e txt.");
  } else if (file.size > massimo * 2 ** 20) {
    rifiuta(v, `Supera ${massimo} MB.`);
  }
  coda.push(v);
  disegna(v);
  prossimo();
}

function accodaFile(file) {
  const scritto = file.length === 1 && file[0].type !== "text/plain" ? titoloScritto() : "";
  for (const f of file) accoda(f, scritto || titoloDaNome(f.name));
}

function rifiuta(v, errore) { Object.assign(v, { stato: "errore", errore, definitivo: !v.registrazione }); }

export function prossimo() {
  if (!sessione.io || coda.some((v) => v.stato === "invio")) return;
  const v = coda.find((x) => x.stato === "attesa");
  if (v) invia(v);
  if (importati && !coda.some((x) => x.testo && x.stato !== "errore")) finitiTesti();
  if (!registrazione) cassetta.gira(v ? 4 : 0);
}

function invia(v) {
  const parametri = new URLSearchParams(v.testo ? {} : { lingua: v.lingua });
  if (v.cartella) parametri.set("progetto", v.cartella);
  const xhr = new XMLHttpRequest();               // fetch non dice quanto ha già mandato
  xhr.open("POST", `/api/${v.testo ? "testi" : "job"}?${parametri}`);
  xhr.setRequestHeader("X-CSRF", sessione.io.csrf);
  xhr.setRequestHeader("X-Titolo", encodeURIComponent(v.titolo.toWellFormed?.() ?? v.titolo));
  xhr.setRequestHeader("Content-Type", v.file.type || "application/octet-stream");
  xhr.upload.onprogress = (e) => { v.quota = e.loaded / e.total; disegna(v); };
  xhr.onloadend = () => {
    if (v.stato !== "invio") return;              // annullato
    if (xhr.status === 201) {
      if (v.testo) importati += 1;
      else document.dispatchEvent(new Event("caricato"));
      togli(v);
      return;
    }
    if (xhr.status === 401) {                     // sessione scaduta: riparte da solo appena si rientra
      Object.assign(v, { stato: "attesa", quota: 0 });
      disegna(v);
      document.dispatchEvent(new Event("scollegato"));
      return;
    }
    let errore = xhr.status ? `Il server ha risposto con un errore (${xhr.status}).` : "Connessione interrotta.";
    try { errore = JSON.parse(xhr.responseText).detail || errore; } catch { /* risposta non JSON */ }
    rifiuta(v, errore);
    v.definitivo &&= [400, 413, 415].includes(xhr.status);       // riprovare non cambierebbe niente
    disegna(v);
    prossimo();
  };
  Object.assign(v, { xhr, stato: "invio", quota: 0 });
  disegna(v);
  xhr.send(v.file);
}

// un messaggio solo alla fine, anche se i file sono cento e anche se l'ultimo è stato rifiutato
async function finitiTesti() {
  messaggio(importati === 1 ? "Testo importato." : `${testiInTutto(importati)} importati.`);
  importati = 0;
  await aggiornaRaccolta();
}

function togli(v) {
  const inviando = v.stato === "invio";
  v.stato = "tolto";
  if (inviando) v.xhr.abort();
  coda.splice(coda.indexOf(v), 1);
  v.riga.remove();
  prossimo();
}

// La riga resta la stessa mentre avanza: si aggiornano solo testo e barra, così un clic non va mai a vuoto.
function disegna(v) {
  if (!v.riga) {
    v.barra = el("i");
    v.dettagli = el("p", { class: "dettagli" });
    v.azioni = el("div", { class: "azioni" });
    v.riga = el("li", { class: colore(v.cartella) },
      el("div", { class: "corpo" }, el("span", { class: "titolo" }, v.titolo), v.dettagli),
      el("span", { class: "durata" }), v.azioni, el("div", { class: "avanzamento" }, v.barra));
    $("caricamenti").append(v.riga);
  }
  v.barra.style.width = `${100 * (v.quota || 0)}%`;
  v.barra.parentElement.hidden = v.stato === "errore";
  const testo = { attesa: "in attesa di partire", errore: v.errore,
    invio: v.quota < 1 ? `carico, ${Math.floor(100 * v.quota)}%` : v.testo ? "caricato" : "caricato, controllo l'audio…" }[v.stato];
  if (v.dettagli.textContent !== testo) v.dettagli.textContent = testo;
  v.dettagli.classList.toggle("urgente", v.stato === "errore");
  if (v.disegnato === v.stato) return;
  v.disegnato = v.stato;
  v.azioni.replaceChildren(...[
    v.stato === "errore" && !v.definitivo && el("button", { class: "bottone", type: "button", onclick: () => { v.stato = "attesa"; disegna(v); prossimo(); } }, "Riprova"),
    v.stato === "errore" && v.registrazione && el("a", { class: "bottone", href: URL.createObjectURL(v.file), download: `${v.titolo}.webm` }, "Salva l'audio"),
    el("button", { class: "tondo", type: "button", title: v.stato === "errore" ? "Togli" : "Annulla", "aria-label": `${v.stato === "errore" ? "Togli" : "Annulla"} «${v.titolo}»`, onclick: () => togli(v) }, icona("chiudi")),
  ].filter(Boolean));
}

for (const [bottone, campo] of [["scegli", "file"], ["importa", "file-testo"], ["importa-primo", "file-testo"]]) {
  $(bottone).addEventListener("click", () => $(campo).click());
}
for (const campo of ["file", "file-testo"]) {
  $(campo).addEventListener("change", (ev) => {
    accodaFile([...ev.target.files]);
    ev.target.value = "";
  });
}

// file trascinati in qualsiasi punto della finestra
let sopra = 0;
const conFile = (e) => sessione.io && e.dataTransfer?.types.includes("Files");
addEventListener("dragenter", (e) => { if (conFile(e)) { sopra += 1; $("lascia").hidden = false; } });
addEventListener("dragleave", (e) => { if (conFile(e)) { sopra -= 1; $("lascia").hidden = sopra <= 0; } });
addEventListener("dragover", (e) => { if (conFile(e)) e.preventDefault(); });
addEventListener("drop", (e) => {
  if (!conFile(e)) return;
  e.preventDefault();
  sopra = 0;
  $("lascia").hidden = true;
  if (location.hash) location.hash = "";
  accodaFile([...e.dataTransfer.files]);
});

// --- registrazione dal microfono ------------------------------------------------------------

let registrazione = null;

export const staRegistrando = () => registrazione !== null;

const cifre = [..."00000"].map((c) => el("b", { "aria-hidden": "true" }, c));
$("contatore").append(...cifre.slice(0, 3), ":", ...cifre.slice(3));

function segna(secondi) {
  const s = Math.floor(secondi);
  const testo = `${String(Math.floor(s / 60)).padStart(3, "0")}${String(s % 60).padStart(2, "0")}`;
  cifre.forEach((c, i) => { if (c.textContent !== testo[i]) c.textContent = testo[i]; });
  $("contatore").setAttribute("aria-label", `Tempo registrato: ${orario(s)}`);
}

function lancetta(livello) {
  $("lancetta").style.transform = `rotate(${-50 + 96 * livello}deg)`;
}

function formatoRegistrazione() {
  for (const t of ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"]) {
    if (window.MediaRecorder?.isTypeSupported(t)) return t;
  }
  return "";
}

const ERRORI_MICROFONO = {
  NotAllowedError: "Microfono non consentito: attivalo nelle impostazioni del browser per questo sito.",
  NotFoundError: "Nessun microfono trovato.",
  NotReadableError: "Il microfono è occupato da un altro programma.",
};

async function registra() {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    $("stato-piastra").textContent = "Questo browser non permette di registrare dal microfono.";
    return;
  }
  let flusso;
  try {
    flusso = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true } });
  } catch (e) {
    $("stato-piastra").textContent = ERRORI_MICROFONO[e.name] || "Il microfono non risponde.";
    return;
  }
  const tipo = formatoRegistrazione(), pezzi = [];
  const registratore = new MediaRecorder(flusso, { mimeType: tipo, audioBitsPerSecond: 32000 });
  const contesto = new AudioContext(), ascolto = contesto.createAnalyser();
  ascolto.fftSize = 2048;
  contesto.createMediaStreamSource(flusso).connect(ascolto);
  registrazione = { registratore, contesto, ascolto, campioni: new Float32Array(ascolto.fftSize), livello: 0,
    prima: 0, da: performance.now(), muto: performance.now(), minuti: sessione.io.limiti.max_minuti };

  registratore.ondataavailable = (e) => {
    if (e.data.size) pezzi.push(e.data);
    if (registratore.state === "recording") batti();         // con la scheda nascosta l'orologio rallenta, i pezzi no
  };
  registratore.onstop = () => {
    flusso.getTracks().forEach((t) => t.stop());
    contesto.close();
    registrazione.veglia?.release();
    clearInterval(registrazione.orologio);
    registrazione = null;
    tasti();
    lancetta(0);
    segna(0);
    cassetta.nastro(0);
    cassetta.gira(0);
    $("stato-piastra").textContent = "";
    if (!pezzi.length) return;
    const quando = new Date().toLocaleString("it-IT", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    accoda(new File(pezzi, "", { type: tipo.split(";")[0] }), titoloScritto() || `Registrazione del ${quando}`);
  };
  registratore.start(10000);                       // un pezzo ogni 10 s: niente picchi di memoria
  registrazione.orologio = setInterval(batti, 250);
  tieniAcceso();
  tasti();
  cassetta.gira(1.5);
  $("stato-piastra").textContent = "Sto registrando.";
  requestAnimationFrame(misura);
}

const trascorsi = () => (registrazione.prima + (registrazione.da ? performance.now() - registrazione.da : 0)) / 1000;

function batti() {
  const secondi = trascorsi(), limite = registrazione.minuti * 60;
  segna(secondi);
  cassetta.nastro(secondi / limite);
  if (secondi >= limite) {
    messaggio(`Registrazione fermata: ${registrazione.minuti} minuti sono il massimo per un file.`);
    registrazione.registratore.stop();
  } else if (registrazione.da) {
    const muto = performance.now() - registrazione.muto > 8000;
    $("stato-piastra").textContent = muto ? "Non sento niente: controlla il microfono." : "Sto registrando.";
  }
}

// Volume vero (RMS) in decibel, da -55 a -5. La lancetta sale in fretta e scende piano, come in un VU meter.
function misura() {
  const r = registrazione;
  if (!r) return;
  r.ascolto.getFloatTimeDomainData(r.campioni);
  const rms = Math.sqrt(r.campioni.reduce((s, c) => s + c * c, 0) / r.campioni.length);
  const volume = r.da ? Math.min(1, Math.max(0, (20 * Math.log10(rms || 1e-6) + 55) / 50)) : 0;
  if (volume > 0.02 || !r.da) r.muto = performance.now();
  r.livello += (volume - r.livello) * (volume > r.livello ? 0.3 : 0.07);
  lancetta(r.livello);
  const cento = Math.round(20 * r.livello) * 5;
  if ($("livello").ariaValueNow !== String(cento)) $("livello").setAttribute("aria-valuenow", cento);
  requestAnimationFrame(misura);
}

function pausa() {
  const r = registrazione;
  if (r.da) {
    r.registratore.pause();
    r.prima += performance.now() - r.da;
    r.da = 0;
    $("stato-piastra").textContent = "In pausa.";
  } else {
    r.registratore.resume();
    r.da = r.muto = performance.now();
    $("stato-piastra").textContent = "Sto registrando.";
  }
  cassetta.gira(r.da ? 1.5 : 0);
  tasti();
}

function tasti() {
  const inPausa = registrazione !== null && !registrazione.da;
  $("registra").hidden = $("scegli").hidden = registrazione !== null;
  $("pausa").hidden = $("ferma").hidden = registrazione === null;
  $("pausa").setAttribute("aria-pressed", String(inPausa));
  $("pausa").lastElementChild.textContent = inPausa ? "Riprendi" : "Pausa";
  $("vista-app").classList.toggle("registrando", registrazione !== null);
  (registrazione ? $("ferma") : $("registra")).focus({ preventScroll: true });
}

// sul telefono lo schermo che si spegne fermerebbe la registrazione
async function tieniAcceso() {
  try { registrazione.veglia = await navigator.wakeLock.request("screen"); } catch { /* non c'è o è negato */ }
}
document.addEventListener("visibilitychange", () => { if (registrazione && !document.hidden) tieniAcceso(); });

$("registra").addEventListener("click", registra);
$("pausa").addEventListener("click", pausa);
$("ferma").addEventListener("click", () => registrazione?.registratore.stop());
