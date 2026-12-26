// La cassetta disegnata: rocchetti che girano a velocità variabile, nastro che passa da uno all'altro.

import { $ } from "./comune.js";

export const menoMovimento = matchMedia("(prefers-reduced-motion: reduce)");
const PIENO = 230, VUOTO = 78;               // raggio del nastro sul rocchetto, dal disegno

export function creaCassetta(contenitore) {
  const disegno = $("modello-cassetta").content.firstElementChild.cloneNode(true);
  contenitore.prepend(disegno);

  const giri = [...disegno.querySelectorAll(".rocchetto")].map((r) => {
    const g = r.animate([{ transform: "rotate(0)" }, { transform: "rotate(-360deg)" }], { duration: 9000, iterations: Infinity });
    g.playbackRate = 0;
    return g;
  });
  let velocita = 0, voluta = 0, fotogramma = 0, ripartenza = 0;

  function passo() {
    velocita += (voluta - velocita) * 0.07;          // parte e si ferma con l'inerzia di un motorino
    if (Math.abs(voluta - velocita) < 0.02) velocita = voluta;
    giri.forEach((g) => { g.playbackRate = velocita; });
    fotogramma = velocita === voluta ? 0 : requestAnimationFrame(passo);
  }

  const cassetta = {
    lato(lettera) {
      disegno.querySelector(".lato").toggleAttribute("hidden", !lettera);
      disegno.querySelector(".lato text").textContent = lettera;
    },
    gira(v) {
      clearTimeout(ripartenza);
      voluta = menoMovimento.matches ? 0 : v;
      if (!fotogramma) fotogramma = requestAnimationFrame(passo);
    },
    // si blocca di colpo, dà uno scossone e dopo un attimo riparte
    inceppa(poi) {
      velocita = voluta = 0;
      giri.forEach((g) => { g.playbackRate = 0; });
      if (menoMovimento.matches) return;
      const x = (n, gradi) => ({ transform: `translate(${n}px, ${-Math.abs(n) / 3}px) rotate(${gradi}deg)` });
      contenitore.animate([x(0, 0), x(-11, -0.7), x(9, 0.5), x(-6, -0.3), x(3, 0.15), x(0, 0)], { duration: 420, easing: "ease-out" });
      ripartenza = setTimeout(() => cassetta.gira(poi), 1100);
    },
    // quota di nastro già passata sul rocchetto di destra, da 0 a 1
    nastro(quota) {
      const raggio = (q) => Math.sqrt(VUOTO ** 2 + (PIENO ** 2 - VUOTO ** 2) * Math.min(1, Math.max(0, q))).toFixed(1);
      const [sinistro, destro] = disegno.querySelectorAll(".nastro");
      sinistro.setAttribute("r", raggio(1 - quota));
      destro.setAttribute("r", raggio(quota));
    },
  };
  return cassetta;
}
