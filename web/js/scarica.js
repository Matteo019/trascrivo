// I formati da scaricare. Il server mette il titolo come nome del file.

import { $, api, el, messaggio, testiInTutto } from "./comune.js";

const FORMATI = [
  ["PDF", ".pdf", "pdf"],
  ["Markdown", ".md", "md"],
  ["Word", ".docx", "docx"],
  ["Testo con riferimenti temporali", ".txt", "txt"],
  ["Testo senza riferimenti temporali", ".txt", "txt&tempi=0"],
  ["Sottotitoli", ".srt", "srt"],
  ["Sottotitoli per il web", ".vtt", "vtt"],
];

function mostra(titolo, voci) {
  $("scarica-titolo").textContent = titolo;
  $("formati").replaceChildren(...voci.map((v) => el("li", {}, v)));
  $("dialogo-scarica").showModal();
}

export function apriScarica(t) {
  mostra("Scarica", FORMATI.map(([nome, estensione, formato]) =>
    el("a", { href: `/api/job/${t.id}/testo?formato=${formato}`, download: "" }, el("span", {}, nome), el("b", {}, estensione))));
}

export function apriScaricaRiassunto(t) {
  mostra("Scarica il riassunto", [["PDF", "pdf"], ["Markdown", "md"]].map(([nome, formato]) =>
    el("a", { href: `/api/job/${t.id}/riassunto?scarica=${formato}`, download: "" }, el("span", {}, nome), el("b", {}, `.${formato}`))));
}

export function apriScaricaInsieme(lista) {
  mostra(`Scarica ${testiInTutto(lista.length)}`, [["Con riferimenti temporali", true], ["Senza riferimenti temporali", false]].map(([nome, tempi]) =>
    el("button", { type: "button", onclick: () => zip(lista, tempi) }, el("span", {}, nome), el("b", {}, ".zip"))));
}

async function zip(lista, tempi) {
  $("dialogo-scarica").close();
  messaggio("Preparazione dell'archivio .zip in corso…", null, null, 60000);
  try {
    const file = URL.createObjectURL(await api("POST", "/api/testi/scarica", { ids: lista.map((t) => t.id), tempi }));
    el("a", { href: file, download: `testi ${new Date().toLocaleDateString("sv")}.zip` }).click();
    setTimeout(() => URL.revokeObjectURL(file), 60000);
    messaggio(`${testiInTutto(lista.length)} nello .zip.`);
  } catch (e) { messaggio(e.message); }
}
