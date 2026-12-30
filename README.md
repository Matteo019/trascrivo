# Trascrizioni — servizio web (trascrivo)

Servizio web di **sola trascrizione in differita**, ospitato su un server di casa. Si accede su invito,
si caricano uno o più file audio (o si registra dal microfono del browser), i file entrano in una coda, un
worker li trascrive **in locale** con Whisper e i testi finiti entrano in una raccolta personale: lì si
leggono, si correggono, si ordinano in progetti e si scaricano.

**Audio e testo non vanno mai a servizi di trascrizione o di AI di terzi**, con una sola eccezione facoltativa e spenta
di base: i [riassunti con Claude](#uso), solo per i testi dell'utente del drive. L'audio viene cancellato appena
la trascrizione è finita; il testo dopo un numero di giorni configurabile (7 di default), a meno che non lo
si conservi, o subito, con un pulsante.

Progetto personale, licenza MIT, fornito così com'è.

## Differenze rispetto all'app desktop

Questo repository è una copia separata dell'app desktop `trascrizione`, che resta com'è.

| | App desktop | Questo servizio |
|---|---|---|
| Dove gira | PC Windows, dashboard locale | Server Linux, Docker, dal browser ovunque |
| Trascrizione | in tempo reale (microfono, audio del PC) | in differita: file caricati o registrati dal browser |
| Motore | Groq, OpenAI, server locale o Whisper sul PC | **solo Whisper locale** (faster-whisper, int8, CPU) |
| Riassunti e chat | sì, con provider AI esterni | **no**; facoltativi per il solo utente del drive, con Claude |
| Utenti | uno | più utenti su invito, ruoli `admin` e `user` |
| Dati | file in `progetti/` | PostgreSQL (testo compreso); audio solo temporaneo |

## Come funziona

```
Browser ─HTTPS─> Cloudflare Tunnel ─> web (FastAPI) ──> PostgreSQL <── worker (faster-whisper)
                                        │                                  │
                                        └──── volume dati: audio temporaneo ┘
```

- **web**: pagine e API, login con sessioni, upload in streaming con limiti, pannello admin. La pagina è
  fatta di HTML, CSS e moduli JavaScript (`web/`), senza framework né passaggi di build.
- **worker**: un job alla volta (prima quelli dell'admin, poi in ordine di arrivo). Converte l'audio con
  ffmpeg, lo trascrive con il VAD attivo e salva un checkpoint ogni pochi secondi: dopo un riavvio
  riprende da dove era. Lavora a blocchi di 10 minuti tagliati nelle pause, quindi la RAM non cresce con la
  durata del file. Ogni ora cancella i dati scaduti e gli eventuali file audio rimasti.
- **db**: PostgreSQL 17 con utenti, sessioni, inviti, progetti con il loro glossario, job
  e testi. Le migrazioni in `trascrivo/migrazioni/` si applicano da sole all'avvio.
- Nessuna porta è aperta sull'host: si arriva al servizio solo dal tunnel di Cloudflare.

## Installazione sul server

Requisiti: Docker con Compose, un Cloudflare Tunnel già attivo in un container (`cloudflared-tunnel`).

```bash
git clone https://github.com/Matteo019/trascrivo.git ~/trascrivo && cd ~/trascrivo
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 32)/" .env
docker compose up -d --build
sh strumenti/collega_tunnel.sh                        # collega cloudflared alla rete del servizio web
docker compose exec web python -m trascrivo crea-admin tua@email.it
```

Poi nella dashboard di Cloudflare (Zero Trust → Networks → Tunnels → il tuo tunnel → *Published
application*): sottodominio a scelta, **Service URL `http://trascrivo-web:8000`**, path vuoto.

Al primo avvio il worker scarica il modello (circa 1,6 GB per `large-v3-turbo`) nel volume `modelli`; dopo non si
collega più a internet.

### Aggiornamenti

A mano, sul server:

```bash
cd ~/trascrivo && git pull --ff-only && docker compose up -d --build
```

`.github/workflows/deploy.yml` a ogni push su `main`:

1. esegue test e lint su GitHub, con un PostgreSQL di prova;
2. se nel repository c'è la variabile `DEPLOY_AUTOMATICO` = `1`, sul **runner self-hosted** del server
   ricostruisce e riavvia lo stack, ricollega il tunnel e aspetta che il servizio risponda.

Il deploy legge i segreti da `~/trascrivo/.env` sul server (o dal percorso nella variabile di repository
`TRASCRIVO_ENV_FILE`): il `.env` non va mai su GitHub. Il workflow non parte con le pull request, perché
il runner esegue codice sul server. Il runner deve essere registrato per questo repository.

Se un aggiornamento porta una migrazione nuova, prima conviene fare un backup del database (il comando è in
[Limiti noti](#limiti-noti)): le migrazioni vanno solo avanti.

## Configurazione (`.env`)

Tutte le impostazioni sono in [.env.example](.env.example). Le principali:

| Variabile | Default | |
|---|---|---|
| `POSTGRES_PASSWORD` | — | obbligatoria, solo lettere e numeri (`openssl rand -hex 32`) |
| `WHISPER_MODELLO` | `large-v3-turbo` | `small`, `medium`, `large-v3-turbo`, `large-v3` |
| `WHISPER_LINGUA` | `it` | `it`, `en`, `auto` |
| `WHISPER_THREAD` / `WHISPER_BEAM` | metà dei core / `5` | velocità contro precisione |
| `LIMITE_MB` / `LIMITE_MINUTI` / `LIMITE_JOB_GIORNO` | 100 / 180 / 20 | limiti predefiniti per utente; l'admin può cambiarli per persona |
| `CONSERVAZIONE_GIORNI` | 7 | dopo quanti giorni si cancella un testo che l'utente non ha conservato |
| `ACCESSI_CHIUSI` | vuoto | ore in cui non si può entrare, ora italiana: `0-9` = da mezzanotte alle 9. Chi è già collegato continua |
| `COOKIE_SICURO` | 1 | **1 in produzione** (HTTPS); 0 solo per provare in locale su `http://` |
| `WORKER_RAM` / `WORKER_CPU` | 4g / 3 | limiti del worker, per lasciare risorse agli altri servizi; con `small` bastano 2g |

Dopo una modifica: `docker compose up -d`.

### Scegliere il modello

```bash
docker compose run --rm -v "$PWD/prova.mp3:/tmp/prova.mp3:ro" worker \
    python strumenti/benchmark_whisper.py /tmp/prova.mp3 --modelli small medium --beam 1 5
```

Stampa tempo, RTF (tempo di calcolo diviso durata dell'audio) e RAM di picco per ogni combinazione. Per la RAM
che userà davvero il worker aggiungi `--secondi 300`: è la durata di un blocco.

## Uso

- **Trascrivere**: trascina o scegli uno o più file (opus/ogg, mp3, wav, m4a, webm), oppure registra dal
  microfono, con pausa e indicatore di livello. Sul telefono, con la pagina
  installata, si manda un audio anche da un'altra app con *Condividi*. Scegli lingua e progetto (il titolo è il nome del file, si cambia dopo aprendo il testo): il glossario del progetto aiuta
  Whisper con i termini tecnici. Con i riassunti accesi, «Automatico» usa i glossari di
  tutti i progetti insieme, e Claude ci aggiunge da solo i termini dei testi che riassume e quelli chiariti in chat. Nella coda vedi la tua posizione e, durante il lavoro, il testo che cresce.
- **Raccolta**: tutti i testi finiti, con data, durata, parole, dimensione e scadenza. Si cercano nel titolo
  e nel contenuto, si ordinano e si filtrano per progetto. Se ne possono scegliere più di uno da spostare,
  conservare, eliminare o scaricare in uno `.zip`.
- **Lettura**: titolo modificabile, tempi nel margine, ricerca, copia, correzione del testo e download in
  `.pdf`, `.docx`, `.md`, `.txt` (con o senza tempi), `.srt` e `.vtt`; un riassunto in `.pdf` o `.md`.
- **Scadenza**: *Conserva* toglie la scadenza a un testo, *Tieni altri 7 giorni* la rimanda, *Elimina* lo
  cancella subito insieme ai dati del job (per 8 secondi si può annullare).
- **Avvisi**: se li attivi dal menu arriva una notifica a fine lavoro, anche con la pagina chiusa. Passa dal
  servizio di notifiche del browser (Google, Mozilla, Apple o Microsoft) come segnale vuoto: niente titoli né
  testi. Uscendo dall'account si spegne. Sul telefono la pagina si può installare come un'app.
- **Testi sul drive** (facoltativo, `DRIVE_*`): i testi di un solo utente stanno in una libreria Seafile e non nel
  database. Ogni testo è un `.txt`, la cartella è il progetto, il nome del file è il titolo: la raccolta apre quei file,
  e una modifica fatta da una parte si vede dall'altra. Lì non scadono; eliminandoli vanno nel cestino della libreria.
  Una trascrizione passa dal database solo finché il drive non l'ha ricevuta.
- **Riassunti con Claude** (facoltativo, `AGENTE=1`, solo per l'utente del drive): un container a parte usa Claude Code con
  l'abbonamento di quell'utente. Ogni testo nuovo si lavora da solo: prende il titolo di quello di cui si parla e, se
  non ha un progetto, va nella cartella dell'azienda o, se è studio, in `ITS/materia`. Il riassunto è un file accanto, `Titolo (lavorato).md`, che lo segue quando cambia nome o cartella. Il
  tasto *Claude Code* apre una chat: Claude chiede quello che non ha capito e con le risposte corregge il riassunto. Nella
  raccolta le *Bacheche* mostrano trascrizioni e riassunti divisi per argomento. Il testo va ad Anthropic. Gli altri
  utenti non hanno né il tasto né i riassunti. L'accesso (`claude setup-token`) sta in un file suo, `CLAUDE_ENV_FILE`:
  web e worker non lo leggono.
- **Modalità privata** (una spunta nell'invito): per dati che non devono restare. Audio cancellato a fine trascrizione;
  testo, riassunto e chat dopo 24 ore; niente drive né *Conserva*. Una trascrizione alla volta, 5 al giorno (si cambia
  in *Limiti*). Con `AGENTE=1` Claude lavora solo quando si preme il tasto, con un solo giro di domande per testo, e
  non usa né riempie i glossari dell'utente del drive. Il testo va ad Anthropic solo in quel caso.
- **Schermate**: ogni sezione sta intera nello schermo; scorrono gli elenchi, i testi e la chat.
- **Admin** (sezione *Admin*): per ogni utente vede file, ore di audio, spazio e ultimo uso; crea link di invito
  monouso (da mandare alla persona: il servizio non invia email), disattiva utenti o li elimina con tutti i loro dati, imposta limiti, vede la coda
  di tutti con i soli metadati, cambia le priorità, annulla i job. **Non vede titoli, testi e progetti** degli
  altri. Gli inviti creano solo utenti normali: un altro amministratore si fa dal server con `crea-admin`.

## Sicurezza e privacy

- Password con Argon2id; sessioni salvate nel database come impronte; cookie `__Host-` `Secure`,
  `HttpOnly`, `SameSite=Strict`; token CSRF su ogni modifica. Cambiare la password scollega gli altri
  dispositivi.
- Limite ai tentativi di accesso falliti: 5 per email e 20 per IP ogni 15 minuti. Le password si calcolano due
  alla volta: molti accessi insieme aspettano, senza riempire la memoria.
- Una richiesta oltre 64 KB si ferma subito. Audio e correzioni hanno limiti loro e si leggono solo
  dopo aver controllato chi li manda.
- Ogni richiesta su job, testi o progetti di un altro utente risponde 404, anche con ID inventati. In una
  selezione mista si lavora solo sui testi propri (verificato dai test).
- Titoli e parole cercate non passano mai negli indirizzi delle richieste; i testi si
  mostrano come testo e non vengono mai interpretati.
- Intestazioni: CSP senza risorse esterne né script inline, niente iframe, `no-referrer`, HSTS.
- Log solo con ID: niente testi, titoli, nomi di file, parole cercate o email. L'unico indirizzo IP è
  quello degli accessi non riusciti (`accesso non riuscito da …`), per il controllo di sicurezza del server.
  Docker tiene al massimo 15 MB di log per servizio.
- Nessuna telemetria, nemmeno quella di ONNX Runtime (`ORT_DISABLE_TELEMETRY`); il modello si carica dal volume senza connettersi a Hugging Face.
- [Privacy e termini](web/privacy.html) si leggono anche senza account e si accettano nell'invito; se cambiano
  (`trascrivo/termini.py`) ognuno li riaccetta prima di continuare. Nome e contatto: `TITOLARE_NOME` e
  `TITOLARE_CONTATTO`. Vanno **fatti controllare a una persona competente**: qui descrivono solo come funziona il servizio.

## Limiti noti

- **Una trascrizione alla volta**: con la CPU del server un file lungo occupa la coda a lungo; gli altri
  aspettano (vedono la loro posizione).
- **Upload limitato dalla banda di casa** e dal limite di **100 MB per richiesta** di Cloudflare Tunnel
  (piano gratuito): un'ora in opus o mp3 ci sta, un WAV lungo no.
- Nessuna email: gli inviti si mandano a mano.
- Nessun backup automatico del database: i testi **conservati** esistono solo lì. A mano:
  `docker exec trascrivo-db pg_dump -U trascrivo trascrivo | gzip > backup.sql.gz`

## Sviluppo e test

```bash
pip install -r requirements-dev.txt
DATABASE_URL_TEST=postgresql://utente:password@localhost:5432/postgres pytest -q
ruff check trascrivo tests strumenti
```

I test usano un PostgreSQL vero (database temporaneo creato e distrutto) e un Whisper finto. Coprono:
priorità della coda, annullamento da admin, isolamento tra utenti (anche nelle selezioni di più testi), CSRF,
raccolta (progetti, ricerca, conservazione, zip), correzione del testo, formati da scaricare,
ripresa dopo un riavvio, cancellazione dell'audio, pulizia dei dati scaduti, log senza testo, rate limiting,
inviti, permessi admin, intestazioni.

## Stato

| | Stato |
|---|---|
| Riassunti automatici e chat con Claude per l'utente del drive | ✅ fatto, spenti di base |
| Rimozione di riassunti, chat, Wikipedia, provider cloud, tempo reale, audio di sistema | ✅ fatto |
| PostgreSQL: utenti, progetti, job, testi, checkpoint | ✅ fatto |
| Coda con priorità admin, un worker, ripresa dopo un riavvio | ✅ fatto |
| Upload con controllo del contenuto, registrazione dal microfono, glossario | ✅ fatto |
| Login, sessioni, CSRF, rate limiting, intestazioni di sicurezza | ✅ fatto |
| Inviti, pannello admin con gli utilizzi, limiti per utente, cambio password | ✅ fatto |
| Raccolta dei testi: progetti, conservazione, ricerca, operazioni su più testi | ✅ fatto |
| Lettura e correzione del testo, download in `.pdf`, `.docx`, `.md`, `.txt`, `.srt`, `.vtt` | ✅ fatto |
| Grafica nuova, caricamento di più file, pausa, testo in diretta, avvisi anche a pagina chiusa | ✅ fatto |
| Cancellazione dell'audio, scadenza del testo, pulizia automatica, log senza contenuti | ✅ fatto |
| Avvisi in pagina, informativa e termini da accettare | ✅ fatto (testi da far controllare) |
| Docker, collegamento al tunnel | ✅ fatto |
| Deploy automatico dal runner | ✅ pronto, si attiva con `DEPLOY_AUTOMATICO` e un runner registrato |
| Benchmark `small`/`medium` sul server | ⏳ da lanciare sul server |
| Route nella dashboard di Cloudflare, `COOKIE_SICURO=1` | ✅ fatto (a mano, vedi Installazione) |
| Upload a pezzi per file oltre 100 MB | 💡 possibile miglioramento |
| Backup automatico del database | 💡 possibile miglioramento |
