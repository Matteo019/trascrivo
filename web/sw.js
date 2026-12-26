// Serve solo alle notifiche: niente cache, così dopo un deploy non resta in giro una pagina vecchia.
self.addEventListener("notificationclick", (ev) => {
  ev.notification.close();
  ev.waitUntil(self.clients.matchAll({ type: "window" }).then((aperte) => (aperte.length ? aperte[0].focus() : self.clients.openWindow("/"))));
});
