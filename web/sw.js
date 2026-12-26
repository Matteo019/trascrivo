// Serve solo agli avvisi: niente cache, così dopo un deploy non resta in giro una pagina vecchia.

// Il server manda un segnale vuoto; che cosa è finito lo si chiede a lui, con la sessione dell'utente
self.addEventListener("push", (ev) => ev.waitUntil((async () => {
  let ultimo = null;
  try {
    const r = await fetch("/api/avvisi/ultimo", { credentials: "same-origin" });
    if (r.ok) ultimo = await r.json();
  } catch { /* senza rete o senza sessione si avvisa lo stesso */ }
  const testo = { completato: "La trascrizione è pronta. Tocca per leggerla.", errore: "Una trascrizione non è riuscita." }[ultimo?.stato];
  await self.registration.showNotification("Trascrivo", {
    body: testo ?? "Una trascrizione è finita.", icon: "/icone/icona-192.png", tag: "fine", renotify: true,
    data: ultimo?.stato === "completato" ? `#testo=${ultimo.id}` : "#corso",
  });
})()));

self.addEventListener("notificationclick", (ev) => {
  ev.notification.close();
  const vai = ev.notification.data ?? "";
  ev.waitUntil((async () => {
    const [aperta] = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (!aperta) return self.clients.openWindow(`/${vai}`);
    aperta.postMessage({ vai });
    return aperta.focus();
  })());
});
