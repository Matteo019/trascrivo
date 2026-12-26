// Tema chiaro o scuro: quello del dispositivo, finché non lo si sceglie col bottone. È uno script normale, non un
// modulo, perché deve agire prima che la pagina si disegni.
{
  const sistema = matchMedia("(prefers-color-scheme: dark)"), radice = document.documentElement;
  let scelto = null;
  try { scelto = localStorage.getItem("tema"); } catch { /* memoria del browser spenta */ }

  const applica = () => {
    const scuro = scelto ? scelto === "scuro" : sistema.matches;
    radice.dataset.theme = scuro ? "dark" : "light";
    document.querySelector("meta[name=theme-color]").content = scuro ? "#171D1A" : "#FFFFFF";
    const bottone = document.getElementById("tema");
    if (!bottone) return;
    bottone.title = `Passa al tema ${scuro ? "chiaro" : "scuro"}`;
    bottone.setAttribute("aria-label", bottone.title);
  };
  applica();
  sistema.addEventListener("change", applica);

  document.addEventListener("DOMContentLoaded", () => {
    applica();
    document.getElementById("tema").addEventListener("click", (e) => {
      scelto = radice.dataset.theme === "dark" ? "chiaro" : "scuro";
      try { localStorage.setItem("tema", scelto); } catch { /* vale solo per questa visita */ }
      if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) { applica(); return; }
      // il tema nuovo entra in un cerchio che si apre dal bottone
      const r = e.currentTarget.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
      const fine = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
      radice.classList.add("tema-in-cambio");
      const cambio = document.startViewTransition(applica);
      cambio.ready.then(() => radice.animate({ clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${fine}px at ${x}px ${y}px)`] },
        { duration: 600, easing: "cubic-bezier(.33, 1, .68, 1)", pseudoElement: "::view-transition-new(root)" })).catch(() => {});
      cambio.finished.finally(() => radice.classList.remove("tema-in-cambio"));
    });
  });
}
