// Le animazioni fatte da qui: sezioni, elenchi, pagine. Quelle di tasti, finestre e menu stanno in stile.css.
// Durano poco e spostano solo opacità e posizione, che anche un telefono lento regge; chi nel dispositivo ha scelto
// «riduci animazioni» non le vede.

export const menoMovimento = matchMedia("(prefers-reduced-motion: reduce)");

const MORBIDA = "cubic-bezier(.22, 1, .36, 1)";

export function muovi(cosa, da, durata = 380, ritardo = 0) {
  if (!cosa || menoMovimento.matches || document.hidden) return null;
  return cosa.animate([da, { opacity: 1, transform: "none" }], { duration: durata, delay: ritardo, easing: MORBIDA, fill: "backwards" });
}

// una dopo l'altra. Di lato, mai in altezza: pagine.js misura le voci in altezza per dividerle
export function inFila(voci, verso = 1, passo = 35) {
  [...voci].filter((v) => v.offsetParent).slice(0, 14).forEach((v, i) => muovi(v, { opacity: 0, transform: `translateX(${26 * verso}px)` }, 360, passo * i));
}

// una sezione entra dal lato in cui sta il suo tasto, un pezzo dopo l'altro
export function presenta(vista, verso) {
  const pezzi = vista.id === "vista-registra" ? vista.firstElementChild.children : vista.children;
  [...pezzi].filter((p) => p.offsetParent).forEach((p, i) => muovi(p, { opacity: 0, transform: verso ? `translateX(${36 * verso}px)` : "translateY(18px)" }, 420, 45 * i));
}

export function salta(cosa) {
  if (menoMovimento.matches) return;
  cosa.animate([{ transform: "scale(1)" }, { transform: "scale(1.45)" }, { transform: "scale(1)" }], { duration: 380, easing: MORBIDA });
}

// una voce tolta scivola via: quella vera non c'è già più, se ne muove una copia
export function vaVia(voce) {
  if (menoMovimento.matches || document.hidden || !voce.offsetParent) return;
  const r = voce.getBoundingClientRect(), copia = voce.parentElement.cloneNode(false);
  copia.removeAttribute("id");
  copia.append(voce.cloneNode(true));
  copia.inert = true;
  Object.assign(copia.style, { position: "fixed", left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px`, margin: 0, zIndex: 8, pointerEvents: "none" });
  document.body.append(copia);
  const via = () => copia.remove();
  copia.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateX(70px)" }], { duration: 260, easing: "ease-in", fill: "forwards" }).finished.then(via, via);
}

// il fondo del tasto acceso scorre da una sezione all'altra
export function creaCursore(barra) {
  const cursore = document.createElement("i");
  cursore.className = "cursore";
  barra.prepend(cursore);
  const segui = () => {
    const a = barra.querySelector("[aria-current]");
    if (!a?.offsetWidth) return;
    Object.assign(cursore.style, { width: `${a.offsetWidth}px`, height: `${a.offsetHeight}px`, transform: `translate(${a.offsetLeft}px, ${a.offsetTop}px)` });
  };
  new ResizeObserver(segui).observe(barra);
  return segui;
}
