// Avvio, percorsi (#corso, #raccolta, #testo=ID, #amministrazione, #invito=TOKEN) e menu dell'account.

import { $, api, chiedi, messaggio, sessione } from "./comune.js";
import { riprendiAvvisi } from "./avvisi.js";
import { lasciaIngresso, mostraIngresso } from "./accesso.js";
import { apriAdmin, chiudiAdmin } from "./admin.js";
import { caricaProgetti } from "./progetti.js";
import { creaCursore, inFila, menoMovimento, presenta } from "./moto.js";
import { aggiornaCoda } from "./coda.js";
import { apriLettura, chiudiLettura, correzioniAperte } from "./lettura.js";
import { caricamentiAperti, prendiCondivisi, prossimo, staRegistrando } from "./carica.js";
import { aggiornaRaccolta, cercate, svuotaCestino } from "./raccolta.js";

// La barra in basso deve stare sempre nello schermo: su certi telefoni la pagina è più alta di quello che si vede
const finestra = window.visualViewport;
function misura() {
  document.documentElement.style.setProperty("--visibile", `${Math.round(finestra.height * finestra.scale)}px`);
}
if (finestra) {
  finestra.addEventListener("resize", misura);
  misura();
}

const VISTE = ["vista-ingresso", "vista-registra", "vista-corso", "vista-raccolta", "vista-lettura", "vista-admin"];
const PERCORSI = { "#corso": "vista-corso", "#raccolta": "vista-raccolta", "#amministrazione": "vista-admin" };
let vista = "", percorso = "";
const muoviCursore = creaCursore($("schede"));

function mostra(nuova) {
  for (const v of VISTE) $(v).hidden = v !== nuova;
  $("testata").hidden = $("schede").hidden = nuova === "vista-ingresso";
  document.body.dataset.vista = nuova;
  for (const a of $("schede").querySelectorAll("a")) {
    if (a.dataset.vista === (nuova === "vista-lettura" ? "vista-raccolta" : nuova)) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  // con correzioni da salvare si va via così solo se scade la sessione: restano lì, e rientrando si riprende
  if (vista === "vista-lettura" && nuova !== vista && !correzioniAperte()) chiudiLettura();
  if (vista === "vista-admin" && nuova !== vista) chiudiAdmin();
  if (nuova !== vista) {
    const prima = VISTE.indexOf(vista), dopo = VISTE.indexOf(nuova);
    muoviCursore();
    presenta($(nuova), prima < 1 || !dopo ? 0 : Math.sign(dopo - prima));
    requestAnimationFrame(() => inFila($(nuova).querySelectorAll(".spazio li, .numeri > *"), Math.sign(dopo - prima) || 1));
  }
  vista = nuova;
}

// dall'accesso all'applicazione si passa con una dissolvenza
function passaA(nuova) {
  if (!document.startViewTransition || menoMovimento.matches) mostra(nuova);
  else document.startViewTransition(() => mostra(nuova));
}

async function vai() {
  if (!sessione.io) return;
  if (correzioniAperte()) {
    if (vista !== "vista-lettura") mostra("vista-lettura");
    if (location.hash === percorso) return;
    const verso = location.hash;
    history.replaceState(null, "", percorso);
    if (!await chiedi("Abbandonare le modifiche?", "Le modifiche non sono state salvate.", "Abbandona")) return;
    history.replaceState(null, "", verso || "/");
    chiudiLettura();
  }
  percorso = location.hash;
  const parti = new URLSearchParams(percorso.slice(1)), testo = parti.get("testo");
  if (testo) {
    mostra("vista-lettura");
    apriLettura(testo, cercate(testo), parti.get("vista") ?? "");
    return;
  }
  let nuova = PERCORSI[percorso] ?? "vista-registra";
  if (nuova === "vista-admin" && sessione.io.ruolo !== "admin") nuova = "vista-registra";
  (vista === "vista-ingresso" ? passaA : mostra)(nuova);
  if (nuova === "vista-admin") apriAdmin();
  aggiornaCoda();
  aggiornaRaccolta();
}
addEventListener("hashchange", vai);

// --- sessione ----------------------------------------------------------------------------------

let ultima = "";               // email di chi era collegato prima che la sessione scadesse

async function entra() {
  sessione.io = await api("GET", "/api/io");
  localStorage.setItem("collegato", "si");
  if (ultima && ultima !== sessione.io.email) { lasciaStare = true; location.replace("/"); return; }    // un'altra persona: via i dati di prima
  ultima = sessione.io.email;
  const { limiti: l, nome, email, ruolo, lingua_predefinita, conservazione_giorni } = sessione.io;
  $("chi").firstElementChild.textContent = nome || email;
  $("menu-email").textContent = email;
  salutaChi(nome);
  $("apri-admin").hidden = ruolo !== "admin";
  document.querySelector(`[name=lingua][value=${lingua_predefinita}]`).checked = true;
  for (const g of document.querySelectorAll(".giorni")) g.textContent = conservazione_giorni;
  if (sessione.io.drive) $("dove-resta").textContent = "Il testo è salvato nel Drive personale fino alla sua eliminazione.";
  if (sessione.io.lavoro) $("dove-resta").textContent = "Testo, riassunto e chat vengono eliminati automaticamente dopo 24 ore: scaricare i contenuti di interesse.";
  $("limiti").textContent = (matchMedia("(pointer: fine)").matches ? "È possibile trascinare i file nella pagina. " : "") +
    `Formati ammessi: opus, ogg, mp3, wav, m4a e webm. Limiti: ${l.max_mb} MB e ${l.max_minuti} minuti per file, ${l.max_job_giorno} file al giorno${sessione.io.lavoro ? ", uno per volta" : ""}.`;
  if (sessione.io.da_accettare) await termini();
  await caricaProgetti();
  if (location.hash.startsWith("#invito=")) history.replaceState(null, "", "/");       // il token non resta nell'indirizzo
  await vai();
  lasciaIngresso();
  riprendiAvvisi();
  navigator.serviceWorker?.register("sw.js").catch(() => {});        // anche senza avvisi: serve a «Condividi»
  prendiCondivisi().catch(() => messaggio("Impossibile aprire l'audio condiviso. Selezionarlo da «Carica file»."));
  prossimo();                    // i file rimasti in attesa quando la sessione è scaduta ripartono
}

// senza accettarli non si va avanti: il server risponde di no a tutto il resto
function termini() {
  const finestra_ = $("dialogo-termini"), modulo = $("form-termini");
  modulo.reset();
  $("errore-termini").textContent = "";
  if (!finestra_.open) finestra_.showModal();
  return new Promise((fatto) => {
    modulo.onsubmit = async (ev) => {
      ev.preventDefault();
      try { await api("POST", "/api/termini", { termini: sessione.io.termini }); } catch (e) { $("errore-termini").textContent = e.message; return; }
      finestra_.close();
      fatto();
    };
  });
}
$("dialogo-termini").addEventListener("cancel", (e) => e.preventDefault());
$("rifiuta-termini").addEventListener("click", async () => {
  try { await api("POST", "/api/uscita"); } catch (e) { $("errore-termini").textContent = e.message; return; }
  localStorage.removeItem("collegato");
  lasciaStare = true;
  location.replace("/");
});

function salutaChi(nome) {
  const adesso = new Date(), ora = adesso.getHours();
  const saluto = ora < 13 ? "Buongiorno" : ora < 18 ? "Buon pomeriggio" : "Buonasera";
  $("saluto").textContent = nome ? `${saluto}, ${nome.split(" ")[0]}` : saluto;
  $("oggi").textContent = adesso.toLocaleDateString("it-IT", { weekday: "long", day: "numeric", month: "long" });
}

function esci() {
  sessione.io = null;
  localStorage.removeItem("collegato");
  mostra("vista-ingresso");
  mostraIngresso(entra);
}

// sessione scaduta: si rientra e si ritrova tutto com'era, con la registrazione, i file in coda e le correzioni
document.addEventListener("scollegato", () => { if (sessione.io) esci(); });

$("esci").addEventListener("click", async () => {
  $("menu").hidePopover();
  const aperto = staRegistrando() || caricamentiAperti() || correzioniAperte();
  if (!await chiedi("Uscire dall'account?", aperto ? "I contenuti non ancora caricati o salvati andranno persi."
    : "Per accedere nuovamente saranno necessarie email e password. Le notifiche su questo dispositivo verranno disattivate.", "Esci")) return;
  await svuotaCestino();
  // se il server non ha chiuso la sessione, mostrare il modulo di accesso farebbe credere di essere usciti
  try { await api("POST", "/api/uscita"); } catch (e) { messaggio(`Disconnessione non riuscita. ${e.message}`); return; }
  localStorage.removeItem("collegato");
  await window.caches?.delete("condivisi");
  lasciaStare = true;
  location.replace("/");                             // ricaricando non resta niente in memoria
});

let lasciaStare = false;
addEventListener("beforeunload", (e) => {
  if (!lasciaStare && (staRegistrando() || caricamentiAperti() || correzioniAperte())) e.preventDefault();
});

// --- menu e password ----------------------------------------------------------------------------------

$("menu").addEventListener("beforetoggle", (e) => {
  if (e.newState !== "open") return;
  const r = $("chi").getBoundingClientRect();
  $("menu").style.top = `${r.bottom + 8}px`;
  $("menu").style.left = `${Math.max(12, Math.min(r.right, innerWidth - 12) - 272)}px`;
});

$("cambia-password").addEventListener("click", () => {
  $("menu").hidePopover();
  $("form-password").reset();
  $("errore-password").textContent = "";
  $("dialogo-account").showModal();
});
$("chiudi-account").addEventListener("click", () => $("dialogo-account").close());
$("form-password").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  $("errore-password").textContent = "";
  try {
    await api("POST", "/api/password", { attuale: f.get("attuale"), nuova: f.get("nuova") });
    $("dialogo-account").close();
    messaggio("Password modificata. Sugli altri dispositivi è necessario effettuare nuovamente l'accesso.");
  } catch (e) { $("errore-password").textContent = e.message; }
});

// --- avvio ----------------------------------------------------------------------------------------------

const invito = new URLSearchParams(location.hash.slice(1)).get("invito");
// senza il segno di un accesso precedente si va dritti al modulo, senza chiedere al server
if (!invito && localStorage.getItem("collegato")) {
  entra().catch(() => { if (!sessione.io) esci(); });
} else {
  mostra("vista-ingresso");
  mostraIngresso(entra, invito);
}
