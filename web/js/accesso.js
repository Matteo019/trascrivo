// Accesso e invito: il modulo è l'etichetta della cassetta. I rocchetti accelerano mentre il server risponde e si
// inceppano se la password è sbagliata.

import { $, api } from "./comune.js";
import { creaCassetta } from "./cassetta.js";

const cassetta = creaCassetta($("cassetta-ingresso"));
const errore = $("errore-ingresso");
let fermati = false;                          // rocchetti fermati con il tasto pausa
let token = null;                             // invito aperto dal link
let riuscito = () => {};

const aRiposo = () => (fermati ? 0 : 1);

// `entrato` si chiama quando la sessione è aperta
export async function mostraIngresso(entrato, invito = null) {
  riuscito = entrato;
  token = invito;
  errore.textContent = "";
  if (token) {
    try {
      const { email } = await api("GET", `/api/invito/${encodeURIComponent(token)}`);
      $("nota-ingresso").textContent = `Invito per ${email}. Scegli una password e il tuo account è pronto.`;
    } catch (e) {
      errore.textContent = e.message;
      token = null;
    }
  }
  const conInvito = Boolean(token);
  $("form-accesso").hidden = $("tasto-accesso").hidden = conInvito;
  $("form-invito").hidden = $("tasto-invito").hidden = !conInvito;
  cassetta.lato(conInvito ? "B" : "A");
  cassetta.gira(aRiposo());
}

export function lasciaIngresso() {
  cassetta.gira(0);
  errore.textContent = "";
  $("form-accesso").reset();
  $("form-invito").reset();
}

async function prova(tasto, richiesta) {
  if (tasto.hasAttribute("aria-busy")) return;
  tasto.setAttribute("aria-busy", "true");
  errore.textContent = "";
  cassetta.gira(8);
  const scatto = new Promise((r) => setTimeout(r, 450));      // il tempo di vedere il nastro partire
  try {
    await richiesta();
    await scatto;
    riuscito();
  } catch (e) {
    await scatto;
    cassetta.inceppa(aRiposo());
    errore.textContent = e.message;
  } finally {
    tasto.removeAttribute("aria-busy");
  }
}

$("form-accesso").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  prova($("tasto-accesso"), async () => {
    try {
      await api("POST", "/api/accesso", { email: f.get("email"), password: f.get("password") });
    } catch (e) {
      $("accesso-password").select();
      throw e;
    }
  });
});

$("form-invito").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  prova($("tasto-invito"), async () => {
    if (f.get("password") !== f.get("ripeti")) throw new Error("Le due password sono diverse.");
    await api("POST", `/api/invito/${encodeURIComponent(token)}`, { nome: f.get("nome"), password: f.get("password") });
  });
});

$("ferma-rocchetti").addEventListener("click", (ev) => {
  fermati = !fermati;
  ev.currentTarget.setAttribute("aria-pressed", String(fermati));
  cassetta.gira(aRiposo());
});

// --- campi password, anche nel cambio password ---------------------------------------

for (const bottone of document.querySelectorAll(".mostra")) {
  const campi = bottone.form.querySelectorAll("input[type=password]");
  const cambia = (visibili) => {
    campi.forEach((c) => { c.type = visibili ? "text" : "password"; });
    bottone.textContent = visibili ? "Nascondi" : "Mostra";
    bottone.setAttribute("aria-label", `${bottone.textContent} ${campi.length > 1 ? "le" : "la"} password`);
  };
  bottone.addEventListener("click", () => cambia(campi[0].type === "password"));
  bottone.form.addEventListener("submit", () => cambia(false));     // così il gestore di password la riconosce
}

for (const [modulo, avviso] of [["form-accesso", "maiuscole-ingresso"], ["form-invito", "maiuscole-ingresso"], ["form-password", "maiuscole-password"]]) {
  const guarda = (e) => {
    const attive = e.target.autocomplete?.endsWith("-password") && e.getModifierState?.("CapsLock");
    $(avviso).textContent = attive ? "Il Bloc Maiusc è attivo." : "";
  };
  for (const evento of ["keydown", "keyup", "click"]) $(modulo).addEventListener(evento, guarda);
  $(modulo).addEventListener("focusout", () => { $(avviso).textContent = ""; });
}
