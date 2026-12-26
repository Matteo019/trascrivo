// Avvio, percorsi (#testo=ID, #amministrazione, #invito=TOKEN) e menu dell'account.

import { $, api, chiedi, messaggio, sessione } from "./comune.js";
import { lasciaIngresso, mostraIngresso } from "./accesso.js";
import { apriAdmin, chiudiAdmin } from "./admin.js";
import { caricaProgetti } from "./progetti.js";
import { menoMovimento } from "./onde.js";
import { aggiornaCoda } from "./coda.js";
import { apriLettura, chiudiLettura, correzioniAperte } from "./lettura.js";
import { caricamentiAperti, prossimo, staRegistrando } from "./carica.js";
import { aggiornaRaccolta, cercate, svuotaCestino } from "./raccolta.js";

const VISTE = ["vista-ingresso", "vista-app", "vista-lettura", "vista-admin"];
let vista = "", percorso = "", puntoElenco = 0, puntoLettura = 0;

function mostra(nuova) {
  for (const v of VISTE) $(v).hidden = v !== nuova;
  $("testata").hidden = nuova === "vista-ingresso";
  // con correzioni da salvare si va via così solo se scade la sessione: restano lì, e rientrando si riprende
  if (vista === "vista-lettura" && nuova !== vista && !correzioniAperte()) chiudiLettura();
  if (vista === "vista-admin" && nuova !== vista) chiudiAdmin();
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
    if (vista !== "vista-lettura") { mostra("vista-lettura"); scrollTo(0, puntoLettura); }
    if (location.hash === percorso) return;
    const verso = location.hash;
    history.replaceState(null, "", percorso);
    if (!await chiedi("Lasciare le correzioni?", "Quello che hai cambiato non è ancora salvato.", "Lasciale")) return;
    history.replaceState(null, "", verso || "/");
    chiudiLettura();
  }
  percorso = location.hash;
  const testo = new URLSearchParams(percorso.slice(1)).get("testo");
  if (testo) {
    if (vista === "vista-app") puntoElenco = scrollY;
    mostra("vista-lettura");
    scrollTo(0, 0);
    apriLettura(testo, cercate(testo));
  } else if (percorso === "#amministrazione" && sessione.io.ruolo === "admin") {
    mostra("vista-admin");
    scrollTo(0, 0);
    apriAdmin();
  } else {
    const daLettura = vista === "vista-lettura";
    (vista === "vista-ingresso" ? passaA : mostra)("vista-app");
    if (daLettura) scrollTo(0, puntoElenco);            // tornando si ritrova l'elenco dov'era
    aggiornaCoda();
    aggiornaRaccolta();
  }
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
  $("limiti").textContent = (matchMedia("(pointer: fine)").matches ? "Puoi anche trascinarli qui. " : "") +
    `File opus, ogg, mp3, wav, m4a e webm, fino a ${l.max_mb} MB e ${l.max_minuti} minuti l'uno, ${l.max_job_giorno} al giorno.`;
  await caricaProgetti();
  if (location.hash.startsWith("#invito=")) history.replaceState(null, "", "/");       // il token non resta nell'indirizzo
  await vai();
  lasciaIngresso();
  prossimo();                    // i file rimasti in attesa quando la sessione è scaduta ripartono
}

function salutaChi(nome) {
  const adesso = new Date(), ora = adesso.getHours();
  const saluto = ora < 13 ? "Buongiorno" : ora < 18 ? "Buon pomeriggio" : "Buonasera";
  $("saluto").textContent = nome ? `${saluto}, ${nome.split(" ")[0]}` : saluto;
  $("oggi").textContent = adesso.toLocaleDateString("it-IT", { weekday: "long", day: "numeric", month: "long" });
}

function esci() {
  sessione.io = null;
  puntoLettura = scrollY;
  localStorage.removeItem("collegato");
  mostra("vista-ingresso");
  mostraIngresso(entra);
}

// sessione scaduta: si rientra e si ritrova tutto com'era, con la registrazione, i file in coda e le correzioni
document.addEventListener("scollegato", () => { if (sessione.io) esci(); });

$("esci").addEventListener("click", async () => {
  $("menu").hidePopover();
  if (staRegistrando() || caricamentiAperti() || correzioniAperte()) {
    if (!await chiedi("Uscire adesso?", "Quello che non hai ancora caricato o salvato andrebbe perso.", "Esci")) return;
  }
  await svuotaCestino();
  // se il server non ha chiuso la sessione, mostrare il modulo di accesso farebbe credere di essere usciti
  try { await api("POST", "/api/uscita"); } catch (e) { messaggio(`Non sei ancora uscito. ${e.message}`); return; }
  localStorage.removeItem("collegato");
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
$("apri-admin").addEventListener("click", () => $("menu").hidePopover());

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
    messaggio("Password cambiata. Sugli altri dispositivi bisogna rientrare.");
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
