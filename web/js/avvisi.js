// Avviso a fine lavoro: nel titolo della scheda e, se l'utente lo attiva, con una notifica del browser.
// La notifica la crea la pagina, quindi arriva solo finché resta aperta: niente servizi esterni.
// Dentro non c'è il titolo del testo: resterebbe nel sistema anche dopo averlo eliminato.

import { $, messaggio } from "./comune.js";

const NOME = document.title;
const concesso = () => window.Notification?.permission === "granted";
let accesi = concesso() && localStorage.getItem("avvisi") === "si";
let nuove = 0;

function segna() { $("avvisi").setAttribute("aria-pressed", String(accesi)); }

$("avvisi").addEventListener("click", async () => {
  if (!accesi) {
    if (!window.Notification || !navigator.serviceWorker) return messaggio("Questo browser non ha le notifiche.");
    if (await Notification.requestPermission() !== "granted") return messaggio("Le notifiche sono bloccate: attivale nelle impostazioni del browser.");
    await navigator.serviceWorker.register("sw.js");
  }
  accesi = !accesi;
  localStorage.setItem("avvisi", accesi ? "si" : "no");
  segna();
  messaggio(accesi ? "Ti avviso quando finisce, finché questa pagina resta aperta." : "Niente più avvisi.");
});

export async function avvisaFine(riuscite, fallite) {
  if (!riuscite && !fallite) return;
  const testo = !riuscite ? "Una trascrizione non è riuscita." : riuscite === 1 ? "Una trascrizione è pronta." : `${riuscite} trascrizioni sono pronte.`;
  messaggio(testo);
  if (!document.hidden) return;
  nuove += riuscite + fallite;
  document.title = `(${nuove}) ${testo} ${NOME}`;
  if (accesi && concesso()) {
    // sui telefoni le notifiche passano solo dal service worker
    const registrazione = await navigator.serviceWorker.register("sw.js");
    registrazione.showNotification(NOME, { body: testo, icon: "icone/icona-192.png", tag: "fine" });
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  nuove = 0;
  document.title = NOME;
});

segna();
