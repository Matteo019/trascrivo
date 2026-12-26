// Avviso a fine lavoro. Il server sveglia il dispositivo anche a pagina chiusa (trascrivo/avvisi.py) e la notifica la
// scrive sw.js. Qui si accende e si spegne. Dentro non c'è il titolo del testo: resterebbe nel sistema anche dopo
// averlo eliminato.

import { $, api, messaggio, sessione } from "./comune.js";

const NOME = document.title;
let accesi = window.Notification?.permission === "granted" && localStorage.getItem("avvisi") === "si";
let nuove = 0;

function segna() { $("avvisi").setAttribute("aria-pressed", String(accesi)); }

function ricorda(si) {
  accesi = si;
  localStorage.setItem("avvisi", si ? "si" : "no");
  segna();
}

const byte = (base64) => Uint8Array.from(atob(base64.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

async function iscrivi() {
  await navigator.serviceWorker.register("sw.js");
  const { pushManager } = await navigator.serviceWorker.ready;
  const chiave = { userVisibleOnly: true, applicationServerKey: byte(sessione.io.chiave_avvisi) };
  let iscrizione;
  try { iscrizione = await pushManager.subscribe(chiave); } catch (e) {
    const vecchia = await pushManager.getSubscription();         // fatta con una chiave che il server non ha più
    if (!vecchia) throw e;
    await vecchia.unsubscribe();
    iscrizione = await pushManager.subscribe(chiave);
  }
  await api("POST", "/api/avvisi", { endpoint: iscrizione.endpoint });
}

$("avvisi").addEventListener("click", async () => {
  if (accesi) {
    ricorda(false);
    messaggio("Niente più avvisi.");
    try {
      await api("DELETE", "/api/avvisi");
      await (await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription())?.unsubscribe();
    } catch (e) { messaggio(e.message); }
    return;
  }
  if (!window.Notification || !window.PushManager || !navigator.serviceWorker) {
    messaggio("Questo browser non ha le notifiche. Su iPhone prima aggiungi la pagina alla schermata Home.");
    return;
  }
  if (await Notification.requestPermission() !== "granted") {
    messaggio("Le notifiche sono bloccate: attivale nelle impostazioni del browser per questo sito.");
    return;
  }
  try {
    await iscrivi();
    ricorda(true);
    messaggio("Fatto. Ti avviso quando finisce, anche con l'app chiusa.");
  } catch { messaggio("Gli avvisi non si sono attivati: il browser non raggiunge il suo servizio di notifiche."); }
});

// a ogni accesso: la sessione è nuova e il server deve sapere di nuovo dove avvisare
export function riprendiAvvisi() { if (accesi) iscrivi().catch(() => {}); }

export function avvisaFine(riuscite, fallite, apri) {
  if (!riuscite && !fallite) return;
  const testo = !riuscite ? "Una trascrizione non è riuscita." : riuscite === 1 ? "Una trascrizione è pronta." : `${riuscite} trascrizioni sono pronte.`;
  messaggio(testo, apri && "Leggi", apri);
  if (!document.hidden) return;
  nuove += riuscite + fallite;
  document.title = `(${nuove}) ${testo} ${NOME}`;
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  nuove = 0;
  document.title = NOME;
});

// toccata una notifica con la pagina già aperta: sw.js dice quale testo mostrare
if (navigator.serviceWorker) navigator.serviceWorker.onmessage = (e) => { if (sessione.io && e.data?.vai) location.hash = e.data.vai; };

segna();
