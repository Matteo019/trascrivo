// Registra dal microfono o prende i file, e li carica uno alla volta.

import { $, el, icona, messaggio, orario, sessione } from "./comune.js";
import { creaOnde } from "./onde.js";
import { colore } from "./progetti.js";

const PEZZO = 32 * 2 ** 20;     // un file più grande si manda a pezzi: Cloudflare ferma gli invii oltre i 100 MB
const RIPROVE = 6;             // la linea che cade non butta via un caricamento lungo
const QUIETE = 0.35;           // le onde quando non succede niente
const onde = creaOnde($("livello"));

// --- coda di caricamento ---------------------------------------------------------------

const coda = [];               // un file alla volta: la banda di casa è una sola
const AUDIO = /\.(opus|ogg|oga|mp3|wav|m4a|mp4|webm)$/i;

export const caricamentiAperti = () => coda.some((v) => !v.definitivo);

const titoloDaNome = (nome) => nome.replace(/\.[^.]{1,5}$/, "").replace(/[_\s]+/g, " ").trim();

export function accoda(file, titolo) {
  const v = { file, titolo, stato: "attesa", mandati: 0, riprove: 0, registrazione: file.name === "",
    progetto: Number($("progetto").value) || null, lingua: document.querySelector("[name=lingua]:checked").value };
  const massimo = sessione.io?.limiti.max_mb;     // a sessione scaduta controlla il server
  if (!v.registrazione && !file.type.startsWith("audio/") && !AUDIO.test(file.name)) {
    rifiuta(v, "Formato non ammesso. Formati supportati: opus, ogg, mp3, wav, m4a e webm.");
  } else if (file.size > massimo * 2 ** 20) {
    rifiuta(v, `Supera ${massimo} MB.`);
  }
  coda.push(v);
  disegna(v);
  prossimo();
  if (sessione.io && !location.hash) location.hash = "#corso";         // si passa a vedere a che punto è
}

function accodaFile(file) {
  for (const f of file) accoda(f, titoloDaNome(f.name));
}

function rifiuta(v, errore) { Object.assign(v, { stato: "errore", errore, definitivo: !v.registrazione }); }

export function prossimo() {
  if (!sessione.io || coda.some((v) => v.stato === "invio")) return;
  const v = coda.find((x) => x.stato === "attesa");
  if (v) invia(v);
  if (!registrazione) onde.forza(v ? 0.8 : QUIETE);
}

function invia(v) {
  const parametri = new URLSearchParams({ lingua: v.lingua });
  if (v.progetto) parametri.set("progetto", v.progetto);
  const intero = v.file.size <= PEZZO, fine = Math.min(v.mandati + PEZZO, v.file.size);
  if (!intero) {
    v.carico ??= idCaso();
    for (const [k, x] of [["carico", v.carico], ["da", v.mandati], ["totale", v.file.size]]) parametri.set(k, x);
  }
  const xhr = new XMLHttpRequest();               // fetch non dice quanto ha già mandato
  xhr.open("POST", `/api/job?${parametri}`);
  xhr.setRequestHeader("X-CSRF", sessione.io.csrf);
  xhr.setRequestHeader("X-Titolo", encodeURIComponent(v.titolo.toWellFormed?.() ?? v.titolo));
  xhr.setRequestHeader("Content-Type", v.file.type || "application/octet-stream");
  xhr.upload.onprogress = (e) => { v.quota = Math.min(1, (v.mandati + e.loaded) / v.file.size); disegna(v); };
  xhr.onloadend = () => {
    if (v.stato !== "invio") return;              // annullato
    if (xhr.status === 201) {
      document.dispatchEvent(new Event("caricato"));
      togli(v);
      return;
    }
    if (!intero) {
      let ricevuti = null;
      try { ricevuti = JSON.parse(xhr.responseText).ricevuti ?? null; } catch { /* risposta non JSON */ }
      if (xhr.status === 202) {
        Object.assign(v, { mandati: ricevuti, riprove: 0 });
        invia(v);
        return;
      }
      const ripreso = xhr.status === 409 && ricevuti !== null && ricevuti < v.file.size;
      if (ripreso) v.mandati = ricevuti;
      // l'ultimo pezzo non si rimanda da soli: il server potrebbe averlo preso, e il file entrerebbe due volte
      if (v.riprove < RIPROVE && (ripreso || ((xhr.status === 0 || xhr.status >= 502) && fine < v.file.size))) {
        v.riprove += 1;
        setTimeout(() => { if (v.stato === "invio") invia(v); }, ripreso ? 0 : 1000 * 2 ** v.riprove);
        return;
      }
      v.riprove = 0;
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
  Object.assign(v, { xhr, stato: "invio", quota: v.mandati / v.file.size || 0 });
  disegna(v);
  xhr.send(intero ? v.file : v.file.slice(v.mandati, fine));
}

// randomUUID c'è solo in https
function idCaso() {
  const b = [...crypto.getRandomValues(new Uint8Array(16))].map((x) => x.toString(16).padStart(2, "0")).join("");
  return b.replace(/(.{8})(.{4})(.{4})(.{4})(.{12})/, "$1-$2-$3-$4-$5");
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
    v.riga = el("li", { class: colore(v.progetto) },
      el("div", { class: "corpo" }, el("span", { class: "titolo" }, v.titolo), v.dettagli),
      el("span", { class: "durata" }), v.azioni, el("div", { class: "avanzamento" }, v.barra));
    $("caricamenti").append(v.riga);
  }
  v.barra.style.width = `${100 * (v.quota || 0)}%`;
  v.barra.parentElement.hidden = v.stato === "errore";
  const testo = { attesa: "in attesa di caricamento", errore: v.errore,
    invio: v.quota < 1 ? `caricamento, ${Math.floor(100 * v.quota)}%` : "verifica del file audio in corso…" }[v.stato];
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

// Su Android un campo che chiede solo audio apre il registratore invece dei file salvati: si apre l'elenco dei file
const ANDROID = /Android/.test(navigator.userAgent);
if (ANDROID) $("file").removeAttribute("accept");

$("scegli").addEventListener("click", async () => {
  if (!ANDROID || !window.showOpenFilePicker) { $("file").click(); return; }
  try {
    const scelti = await window.showOpenFilePicker({ multiple: true });
    accodaFile(await Promise.all(scelti.map((s) => s.getFile())));
  } catch (e) {
    if (e.name !== "AbortError") $("file").click();
  }
});

// gli audio mandati qui con «Condividi» da un'altra app (sw.js)
export async function prendiCondivisi() {
  if (!window.caches || !await caches.has("condivisi")) return;
  const deposito = await caches.open("condivisi"), file = [];
  for (const chiave of await deposito.keys()) {
    const r = await deposito.match(chiave);
    // chi lo toglie lo prende: con due finestre aperte non entra due volte
    if (r && await deposito.delete(chiave)) {
      file.push(new File([await r.blob()], decodeURIComponent(r.headers.get("X-Nome")), { type: r.headers.get("Content-Type") }));
    }
  }
  accodaFile(file);
}
$("file").addEventListener("change", (ev) => {
  accodaFile([...ev.target.files]);
  ev.target.value = "";
});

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
  accodaFile([...e.dataTransfer.files]);
  location.hash = "#corso";
});

// --- registrazione dal microfono ------------------------------------------------------------

let registrazione = null;

export const staRegistrando = () => registrazione !== null;

function segna(secondi) {
  const testo = orario(secondi);
  if ($("contatore").textContent === testo) return;
  $("contatore").textContent = testo;
  $("contatore").setAttribute("aria-label", `Tempo registrato: ${testo}`);
}

function formatoRegistrazione() {
  for (const t of ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"]) {
    if (window.MediaRecorder?.isTypeSupported(t)) return t;
  }
  return "";
}

const ERRORI_MICROFONO = {
  NotAllowedError: "Accesso al microfono non consentito: abilitarlo nelle impostazioni del browser.",
  NotFoundError: "Nessun microfono rilevato.",
  NotReadableError: "Il microfono è in uso da un'altra applicazione.",
};

async function registra() {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    $("stato-registra").textContent = "Il browser in uso non supporta la registrazione dal microfono.";
    return;
  }
  let flusso;
  try {
    flusso = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true } });
  } catch (e) {
    $("stato-registra").textContent = ERRORI_MICROFONO[e.name] || "Il microfono non risponde.";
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
    onde.forza(QUIETE);
    $("stato-registra").textContent = "";
    if (!pezzi.length) return;
    const quando = new Date().toLocaleString("it-IT", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    accoda(new File(pezzi, "", { type: tipo.split(";")[0] }), `Registrazione del ${quando}`);
  };
  registratore.start(10000);                       // un pezzo ogni 10 s: niente picchi di memoria
  registrazione.orologio = setInterval(batti, 250);
  tieniAcceso();
  tasti();
  segna(0);
  $("stato-registra").textContent = "Registrazione in corso.";
  requestAnimationFrame(misura);
}

const trascorsi = () => (registrazione.prima + (registrazione.da ? performance.now() - registrazione.da : 0)) / 1000;

function batti() {
  const secondi = trascorsi(), limite = registrazione.minuti * 60;
  segna(secondi);
  if (secondi >= limite) {
    messaggio(`Registrazione terminata: raggiunta la durata massima di ${registrazione.minuti} minuti.`);
    registrazione.registratore.stop();
  } else if (registrazione.da) {
    const muto = performance.now() - registrazione.muto > 8000;
    $("stato-registra").textContent = muto ? "Nessun segnale audio rilevato: verificare il microfono." : "Registrazione in corso.";
  }
}

// Volume vero (RMS) in decibel, da -55 a -5. Le onde salgono in fretta e scendono piano.
function misura() {
  const r = registrazione;
  if (!r) return;
  r.ascolto.getFloatTimeDomainData(r.campioni);
  const rms = Math.sqrt(r.campioni.reduce((s, c) => s + c * c, 0) / r.campioni.length);
  const volume = r.da ? Math.min(1, Math.max(0, (20 * Math.log10(rms || 1e-6) + 55) / 50)) : 0;
  if (volume > 0.02 || !r.da) r.muto = performance.now();
  r.livello += (volume - r.livello) * (volume > r.livello ? 0.3 : 0.07);
  onde.forza(r.livello);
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
    $("stato-registra").textContent = "In pausa.";
  } else {
    r.registratore.resume();
    r.da = r.muto = performance.now();
    $("stato-registra").textContent = "Registrazione in corso.";
  }
  tasti();
}

function tasti() {
  const inPausa = registrazione !== null && !registrazione.da;
  $("registra").hidden = $("scegli").hidden = registrazione !== null;
  $("pausa").hidden = $("ferma").hidden = $("contatore").hidden = registrazione === null;
  $("pausa").setAttribute("aria-pressed", String(inPausa));
  $("pausa").lastElementChild.textContent = inPausa ? "Riprendi" : "Pausa";
  $("vista-registra").classList.toggle("registrando", registrazione !== null);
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
