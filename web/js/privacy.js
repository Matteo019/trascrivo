// Chi gestisce il servizio e per quanto restano i testi stanno nella configurazione del server, non nella pagina.
try {
  const { nome, contatto, giorni } = await (await fetch("/api/informazioni")).json();
  for (const e of document.querySelectorAll(".giorni")) e.textContent = giorni;
  if (nome) for (const e of document.querySelectorAll(".titolare")) e.textContent = nome;
  if (contatto) for (const e of document.querySelectorAll(".contatto")) {
    const a = document.createElement("a");
    a.href = `mailto:${contatto}`;
    a.textContent = contatto;
    e.replaceChildren(a);
  }
} catch { /* restano le parole generiche */ }
