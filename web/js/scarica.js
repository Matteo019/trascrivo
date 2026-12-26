// I formati da scaricare. Il server mette il titolo come nome del file.

import { $, api, el, messaggio, testiInTutto } from "./comune.js";

const FORMATI = [
  ["Word", ".docx", "docx"],
  ["Testo con i tempi", ".txt", "txt"],
  ["Testo senza tempi", ".txt", "txt&tempi=0"],
  ["Sottotitoli", ".srt", "srt"],
  ["Sottotitoli per il web", ".vtt", "vtt"],
];
const SENZA_TEMPI = [["Testo", ".txt", "txt"], ["Word", ".docx", "docx"]];

function mostra(titolo, voci) {
  $("scarica-titolo").textContent = titolo;
  $("formati").replaceChildren(...voci.map((v) => el("li", {}, v)));
  $("dialogo-scarica").showModal();
}

export function apriScarica(t, conTempi = !t.importato) {
  mostra("Scarica", (conTempi ? FORMATI : SENZA_TEMPI).map(([nome, estensione, formato]) =>
    el("a", { href: `/api/job/${t.id}/testo?formato=${formato}`, download: "" }, el("span", {}, nome), el("b", {}, estensione))));
}

export function apriScaricaInsieme(lista) {
  mostra(`Scarica ${testiInTutto(lista.length)}`, [["Con i tempi", true], ["Senza tempi", false]].map(([nome, tempi]) =>
    el("button", { type: "button", onclick: () => zip(lista, tempi) }, el("span", {}, nome), el("b", {}, ".zip"))));
}

async function zip(lista, tempi) {
  $("dialogo-scarica").close();
  messaggio("Preparo lo .zip…", null, null, 60000);
  try {
    const file = URL.createObjectURL(await api("POST", "/api/testi/scarica", { ids: lista.map((t) => t.id), tempi }));
    el("a", { href: file, download: `testi ${new Date().toLocaleDateString("sv")}.zip` }).click();
    setTimeout(() => URL.revokeObjectURL(file), 60000);
    messaggio(`${testiInTutto(lista.length)} nello .zip.`);
  } catch (e) { messaggio(e.message); }
}
