> ⚠️ **BOZZA — NON PUBBLICARE COSÌ COM'È.**
> Questo testo è una bozza scritta per descrivere come funziona tecnicamente il servizio. Deve essere
> **controllato e completato da una persona competente** (consulente privacy o legale) prima della
> pubblicazione. Non afferma e non garantisce la conformità al GDPR o ad altre norme.
> Le parti tra [parentesi quadre] vanno completate.

# Informativa sul trattamento dei dati personali — Trascrizioni

Ultimo aggiornamento: [data]

## 1. Chi tratta i dati

**Titolare del trattamento:** [nome e cognome / ragione sociale], [indirizzo], contatto: [email dedicata].

Il servizio è gestito da una persona privata, su un server di sua proprietà, ed è accessibile **solo su
invito**. [Da valutare con il consulente: se e in che misura il servizio rientri nell'uso personale o
domestico, e il ruolo di chi lo usa rispetto alle persone registrate.]

## 2. Cosa fa il servizio

Permette agli utenti invitati di caricare file audio, o di registrarli dal browser, e di ottenerne la
trascrizione in testo. La trascrizione avviene **sul server del titolare**, con un modello di riconoscimento
vocale eseguito in locale (Whisper). Audio e testo **non vengono inviati a servizi di trascrizione o di
intelligenza artificiale di terzi**. [Se attivi, i riassunti con Claude riguardano solo i testi dell'account del
titolare, che li manda ad Anthropic: i testi degli altri utenti non ci passano mai.]

I testi finiti restano in una raccolta personale, dove l'utente può leggerli, correggerli, ordinarli in
progetti, cercarli e scaricarli.

## 3. Quali dati trattiamo

| Dato | Perché | Per quanto tempo |
|---|---|---|
| Email, nome, password (salvata solo come hash Argon2) | Creare e proteggere l'account | Finché l'account esiste [definire la cancellazione degli account inattivi] |
| File audio caricati o registrati | Fare la trascrizione | **Cancellati appena la trascrizione è terminata**, anche in caso di errore o annullamento |
| Testo delle trascrizioni, anche parziale durante il lavoro, con le correzioni dell'utente | Permettere all'utente di leggerlo, correggerlo, cercarlo e scaricarlo | **[7] giorni**, che l'utente può prolungare, oppure **senza scadenza** se sceglie "Conserva"; meno se lo elimina prima con il pulsante "Elimina" |
| Titolo del testo (proposto dal nome del file, modificabile) | Riconoscere e cercare i testi | Come il testo |
| Dati del job (stato, date, durata dell'audio, lingua, progetto, eventuale errore tecnico) | Gestire la coda e l'assistenza | Come il testo; i job falliti o annullati per [7] giorni |
| Progetti: nome e glossario (parole scritte dall'utente) | Ordinare i testi e migliorare il riconoscimento dei termini tecnici | Finché l'utente non elimina il progetto |
| Conti di utilizzo: file e minuti di audio al giorno, data dell'ultimo uso | Far vedere all'amministratore quanto viene usato il servizio | Finché l'account esiste [valutare un limite] |
| Indirizzo del dispositivo presso il servizio di notifiche del browser, solo se l'utente attiva gli avvisi | Avvisare a fine lavoro | Finché l'utente li spegne, esce o la sessione scade |
| Cookie tecnico di sessione | Tenere l'utente collegato | Fino all'uscita o a [7] giorni |
| Impronte (hash) di indirizzo IP ed email dei tentativi di accesso falliti | Proteggere gli account da tentativi ripetuti | 24 ore |
| Indirizzo IP in chiaro dei tentativi di accesso falliti, nei log tecnici del server | Accorgersi di chi prova a entrare senza averne diritto | Finché restano negli ultimi 15 MB di log, poi si cancellano da soli [indicare all'incirca quanto tempo è] |

Il nome di un file caricato **viene salvato come titolo** del testo, senza l'estensione: l'utente può
cambiarlo quando vuole. I log tecnici del servizio contengono identificativi interni e l'indirizzo IP dei
tentativi di accesso falliti, mai testi, titoli, nomi dei file, parole cercate o email.

Nel browser dell'utente, oltre al cookie di sessione, restano soltanto tre preferenze: se è collegato, se
vuole gli avvisi a fine lavoro e in che ordine vuole vedere i testi. Gli avvisi
arrivano dal servizio di notifiche del browser (vedi il punto 6) e non contengono titoli né testi.

Non usiamo cookie di profilazione, strumenti di analisi o pubblicità. I dati non vengono usati per
addestrare modelli né per altri scopi.

## 4. Dati di altre persone contenuti nell'audio

Le registrazioni possono contenere la voce e le parole di altre persone (per esempio docenti o colleghi).
**L'utente che carica l'audio deve aver informato queste persone** e, dove necessario, averne ottenuto il
consenso o avere un'altra base giuridica valida. [Da approfondire con il consulente: ruoli e responsabilità
dell'utente rispetto ai terzi registrati.]

## 5. Base giuridica

[Da definire con il consulente: ad esempio esecuzione del servizio richiesto dall'utente (art. 6.1.b GDPR)
per account e trascrizioni; legittimo interesse alla sicurezza (art. 6.1.f) per la protezione degli accessi.]

## 6. Chi altro vede i dati

- **Cloudflare, Inc.** fornisce il collegamento sicuro (HTTPS) tra internet e il server. Il traffico, file
  audio compresi, **transita cifrato attraverso la rete di Cloudflare**, che ne termina la cifratura TLS
  prima di inoltrarlo al server. Cloudflare non conserva i contenuti come parte del servizio, ma è un
  fornitore che tratta i dati in transito. [Verificare con il consulente le condizioni contrattuali (DPA) e
  i trasferimenti extra UE.]
- **Il servizio di notifiche del browser** (Google, Mozilla, Apple o Microsoft), solo se l'utente attiva gli
  avvisi: riceve un segnale vuoto che sveglia il dispositivo, senza titoli né testi.
- **L'amministratore del servizio** vede l'elenco degli utenti, quanto usano il servizio (file, minuti, spazio,
  ultimo uso) e lo stato dei job (data, durata, esito), ma il
  servizio **non gli mostra titoli, testi e progetti** degli altri utenti. Ha accesso tecnico al server e
  quindi, in linea di principio, ai dati memorizzati. [Descrivere le misure organizzative adottate.]
- [Se attivi, i testi sul drive riguardano solo l'account del titolare, su un server del titolare.]
- Nessun altro destinatario. I dati non vengono venduti né ceduti.

## 7. Dove sono i dati

Su un server fisico del titolare in Italia ([città]), in un database PostgreSQL e in una cartella
temporanea per l'audio. [Indicare le misure di sicurezza: cifratura del disco, backup e loro conservazione,
aggiornamenti. Se si fanno backup, dire per quanto tempo vi resta un testo che l'utente ha eliminato.]

## 8. I tuoi diritti

Puoi chiedere accesso, rettifica, cancellazione, limitazione, portabilità e opporti al trattamento,
scrivendo a [email]. Puoi correggere, scaricare e cancellare i tuoi testi in autonomia; dopo aver premuto
"Elimina" hai qualche secondo per ripensarci, poi la cancellazione è definitiva. Hai diritto di proporre
reclamo al Garante per la protezione dei dati personali (www.garanteprivacy.it).

## 9. Avvertenze

- La trascrizione automatica può contenere errori.

## 10. Modifiche

[Come vengono comunicate le modifiche a questa informativa.]
