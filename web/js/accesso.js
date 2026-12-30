// Accesso e invito: due moduli nello stesso posto.

import { $, api } from "./comune.js";

const errore = $("errore-ingresso"), moduli = [$("form-accesso"), $("form-invito")];
let versione = "";                            // di «Privacy e termini», quella che si sta accettando
let token = null;                             // invito aperto dal link
let riuscito = () => {};

// Di notte gli accessi possono essere chiusi: lo decide il server, qui si mostra solo quanto manca
let sveglia = 0;
async function guardaOrario() {
  clearTimeout(sveglia);
  let s;
  try { s = await api("GET", "/api/accessi"); } catch { return; }       // nel dubbio il modulo resta: tanto risponde il server
  $("soglia-chiusa").hidden = s.aperti;
  $("soglia-aperta").hidden = !s.aperti;
  if (s.aperti) return;
  const ore = Math.floor(s.mancano_s / 3600), minuti = Math.ceil((s.mancano_s % 3600) / 60);
  const quante = [ore && (ore === 1 ? "1 ora" : `${ore} ore`), minuti && (minuti === 1 ? "1 minuto" : `${minuti} minuti`)].filter(Boolean);
  $("riapre").textContent = s.riapre;
  $("mancano").textContent = `Tra ${quante.join(" e ")}.`;
  $("notte-passata").style.width = `${100 * (1 - s.mancano_s / s.durata_s)}%`;
  sveglia = setTimeout(guardaOrario, Math.min(60, s.mancano_s + 1) * 1000);
}

function pulisci() {
  errore.textContent = "";
  for (const m of moduli) m.classList.remove("rifiutato");
}

// `entrato` si chiama quando la sessione è aperta
export async function mostraIngresso(entrato, invito = null) {
  riuscito = entrato;
  token = invito;
  pulisci();
  let nota = "Accesso consentito esclusivamente su invito.";
  if (token) {
    try {
      const { email, termini } = await api("GET", `/api/invito/${encodeURIComponent(token)}`);
      versione = termini;
      nota = `Invito destinato a ${email}. Impostare una password per completare la registrazione.`;
    } catch (e) {
      errore.textContent = e.message;
      token = null;
    }
  }
  const conInvito = Boolean(token);
  $("titolo-ingresso").textContent = conInvito ? "Creazione dell'account" : "Accedi";
  $("nota-ingresso").textContent = nota;
  $("form-accesso").hidden = conInvito;
  $("form-invito").hidden = !conInvito;
  guardaOrario();
}

export function lasciaIngresso() {
  clearTimeout(sveglia);
  pulisci();
  for (const m of moduli) m.reset();
}

async function prova(modulo, richiesta) {
  const tasto = modulo.querySelector("[type=submit]");
  if (tasto.hasAttribute("aria-busy")) return;
  tasto.setAttribute("aria-busy", "true");
  pulisci();
  try {
    await richiesta();
    riuscito();
  } catch (e) {
    errore.textContent = e.message;
    modulo.classList.add("rifiutato");
    guardaOrario();                           // può essere passata la mezzanotte con la pagina aperta
  } finally {
    tasto.removeAttribute("aria-busy");
  }
}
for (const m of moduli) m.addEventListener("input", () => m.classList.remove("rifiutato"));

$("form-accesso").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  prova(ev.target, async () => {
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
  prova(ev.target, async () => {
    if (f.get("password") !== f.get("ripeti")) throw new Error("Le password inserite non coincidono.");
    await api("POST", `/api/invito/${encodeURIComponent(token)}`, { nome: f.get("nome"), password: f.get("password"), termini: versione });
  });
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

for (const modulo of [...moduli, $("form-password")]) {
  const avviso = modulo.querySelector("[role=status]");
  const guarda = (e) => {
    const attive = e.target.autocomplete?.endsWith("-password") && e.getModifierState?.("CapsLock");
    avviso.textContent = attive ? "Bloc Maiusc attivo." : "";
  };
  for (const evento of ["keydown", "keyup", "click"]) modulo.addEventListener(evento, guarda);
  modulo.addEventListener("focusout", () => { avviso.textContent = ""; });
}
