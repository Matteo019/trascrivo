// Le onde audio: barre verdi che salgono e scendono con il picco che scorre verso destra. Mentre si registra seguono
// la voce vera.

import { el } from "./comune.js";

export const menoMovimento = matchMedia("(prefers-reduced-motion: reduce)");

export function creaOnde(contenitore, quante = 64) {
  const barre = Array.from({ length: quante }, () => el("i"));
  contenitore.append(...barre);
  // ogni barra ha la sua altezza, e tutte sfumano verso i lati
  const alte = barre.map((_, i) => 0.45 + 0.55 * Math.abs(Math.sin(i * 1.9) * Math.cos(i * 0.7 + 1)));
  const lato = barre.map((_, i) => Math.sin((Math.PI * (i + 0.5)) / quante) ** 1.3);
  let voluta = 0.35, forza = 0.35, viva = false, inVista = false;

  function disegna(t) {
    const s = t / 1000;
    forza += (voluta - forza) * 0.12;
    barre.forEach((b, i) => {
      const onda = 0.5 + 0.5 * Math.sin(s * 3.1 - i * 0.32);
      const vibrato = 0.5 + 0.5 * Math.sin(s * 7.3 + i * 1.7) * Math.sin(s * 2.2 + i * 0.45);
      b.style.transform = `scaleY(${(0.05 + 0.95 * forza * alte[i] * (0.25 + 0.75 * onda * (0.55 + 0.45 * vibrato))).toFixed(3)})`;
      b.style.opacity = ((0.2 + 0.8 * Math.min(1, forza)) * lato[i]).toFixed(3);
    });
  }
  function passo(t) {
    viva = inVista && !menoMovimento.matches;
    if (!viva) return;
    disegna(t);
    requestAnimationFrame(passo);
  }
  disegna(1000);
  // fuori dallo schermo non si muove niente
  new IntersectionObserver(([e]) => {
    inVista = e.isIntersecting;
    if (inVista && !viva) requestAnimationFrame(passo);
  }).observe(contenitore);

  // da 0, quasi ferme, a 1
  return { forza(v) { voluta = v; if (menoMovimento.matches) { forza = v; disegna(1000); } } };
}
