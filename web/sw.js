// Serve agli avvisi e agli audio condivisi da altre app. La pagina non si tiene in cache: così dopo un deploy non ne
// resta in giro una vecchia.

// Il server manda un segnale vuoto; che cosa è finito lo si chiede a lui, con la sessione dell'utente
self.addEventListener("push", (ev) => ev.waitUntil((async () => {
  let ultimo = null;
  try {
    const r = await fetch("/api/avvisi/ultimo", { credentials: "same-origin" });
    if (r.ok) ultimo = await r.json();
  } catch { /* senza rete o senza sessione si avvisa lo stesso */ }
  const testo = { completato: "La trascrizione è pronta. Tocca per leggerla.", errore: "Una trascrizione non è riuscita." }[ultimo?.stato];
  await self.registration.showNotification("Trascrivo", {
    body: testo ?? "Una trascrizione è finita.", icon: "/icone/icona-192.png?v=2", tag: "fine", renotify: true,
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

// «Condividi» da un'altra app, per esempio dai memo vocali del telefono: gli audio aspettano qui, sul telefono,
// finché la pagina si apre e li mette in coda (carica.js). Dal server non passa niente
self.addEventListener("fetch", (ev) => {
  if (ev.request.method !== "POST" || new URL(ev.request.url).pathname !== "/condividi") return;
  ev.respondWith((async () => {
    try {
      const audio = (await ev.request.formData()).getAll("audio"), deposito = await caches.open("condivisi");
      for (const f of audio) {
        await deposito.put(`/condivisi/${crypto.randomUUID()}`, new Response(f, {
          headers: { "Content-Type": f.type || "application/octet-stream", "X-Nome": encodeURIComponent(f.name) } }));
      }
    } catch { /* memoria piena: si apre la pagina, da lì il file si sceglie a mano */ }
    return Response.redirect("/", 303);
  })());
});
