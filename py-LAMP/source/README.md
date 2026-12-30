# py-LAMP 1.1

<p align="center"><b>Programmi portatili per Windows 10/11 a 64 bit</b><br>
<i>Portable programs for 64-bit Windows 10/11</i></p>

<p align="center"><a href="https://pyportapack.github.io/"><img src="https://raw.githubusercontent.com/pyportapack/py-PortaPack/main/alternative-icons/viola_pack.svg" width="96" alt="Sito di py-PortaPack"><br><b>pyportapack.github.io</b></a><br>il sito: i pack, i programmi e i download<br><i>the website: packs, programs and downloads</i></p>

<table align="center">
  <tr>
    <td align="center" valign="top" width="20%"><a href="https://github.com/pyportapack/py-PortaPack"><img src="https://raw.githubusercontent.com/pyportapack/py-PortaPack/main/alternative-icons/azzurro_py-PortaPack.svg" width="80" alt="py-PortaPack"><br><b>py-PortaPack</b></a><br>la suite portabile e il suo menu, nato come clone Python del menu di winPenPack<br><i>the portable suite and its menu, which started as a Python clone of the winPenPack menu</i></td>
    <td align="center" valign="top" width="20%"><a href="https://github.com/pyportapack/py-Launch"><img src="https://raw.githubusercontent.com/pyportapack/py-PortaPack/main/alternative-icons/verde_O.svg" width="80" alt="py-Launch"><br><b>py-Launch</b></a><br>il launcher che rende portatile un programma<br><i>the launcher that makes a program portable</i></td>
    <td align="center" valign="top" width="20%"><a href="https://github.com/pyportapack/py-Software"><img src="https://raw.githubusercontent.com/pyportapack/py-PortaPack/main/alternative-icons/arancio_B.svg" width="80" alt="py-Software"><br><b>py-Software</b></a><br>i progetti dei launcher, uno per programma<br><i>launcher projects, one per program</i></td>
    <td align="center" valign="top" width="20%"><a href="https://github.com/pyportapack/py-MultiPack"><img src="https://raw.githubusercontent.com/pyportapack/py-PortaPack/main/alternative-icons/rosso_D.svg" width="80" alt="py-MultiPack"><br><b>py-MultiPack</b></a><br>avvia insieme più suite, con o senza unità virtuali<br><i>starts several suites together, with or without virtual drives</i></td>
    <td align="center" valign="top" width="20%"><a href="https://sourceforge.net/projects/py-portapack/files/"><img src="https://raw.githubusercontent.com/pyportapack/py-PortaPack/main/alternative-icons/blu_S.svg" width="80" alt="Download"><br><b>Download</b></a><br>i pacchetti pronti su SourceForge<br><i>ready-made packages on SourceForge</i></td>
  </tr>
</table>

Ogni programma si avvia da una sua cartella, anche su una chiavetta USB, e tiene
lì impostazioni, profilo e dati, senza installazione. I launcher `py-<Nome>.exe`
sono compilati con py-Launch, nato come clone Python di X-Launcher 1.5.4;
py-PortaPack Menu, nato come clone Python del menu di winPenPack, li raccoglie e
li avvia;
py-MultiPack avvia insieme più suite tenute una accanto all'altra.

*Each program starts from its own folder, even on a USB stick, and keeps its
settings, profile and data there, without installation. The `py-<Name>.exe`
launchers are built with py-Launch, which started as a Python clone of X-Launcher
1.5.4; py-PortaPack Menu, which started as a Python clone of the winPenPack
menu, gathers and starts them; py-MultiPack starts several side-by-side suites together.*

---

*Portable Apache, PHP, MariaDB, MySQL, Redis and Mailpit for the py-PortaPack suite.*
Apache, PHP, MariaDB, MySQL, Redis e Mailpit portatili per la suite
[py-PortaPack](https://pyportapack.github.io/). · [English version](README.en.md)

## Cosa fa

- Avvia un server web sul PC, anche da una chiavetta USB, senza installare
  nulla e senza essere amministratore. Risponde solo a questo PC (`127.0.0.1`).
- Ogni sito ha il suo indirizzo, `http://nome.localhost`, senza toccare il file
  hosts di Windows; con una spunta diventa `https://`.
- **Ogni sito ha la sua versione di PHP e il suo motore SQL**, e versioni
  diverse funzionano insieme. Si cambiano dall'elenco dei siti; se la versione
  non c'è, py-LAMP chiede se installarla.
- **Mailpit** riceve la posta mandata da tutti i siti e la mostra nel browser:
  nessun messaggio parte davvero.
- **Redis** e **opcache** sono già pronti, per i siti che hanno bisogno di
  velocità.
- Importa i siti da **Laragon 6**, **Laragon 8** e **XAMPP** copiandoli: nella
  cartella di origine non cambia nulla. Un sito Laravel per MySQL o MariaDB che
  arriva senza il suo database ne riceve uno nuovo, già scritto nel `.env`.
- Crea siti nuovi **già pronti all'uso**: WordPress, Joomla, Moodle, e107, phpBB,
  MediaWiki e Laravel; oppure vuoti, vuoti con database, da un archivio (zip, tgz, 7z) o da una
  cartella. Ogni programma è un file INI: per aggiungerne uno basta crearne un
  altro in `User\LAMP\recipes`, le istruzioni sono in `LEGGIMI.txt`.

- **Duplica** e **rinomina** un sito: file, dati, database e indirizzo.
- Fa il **backup di un sito** in uno zip, con i file, i dati e il database, e lo
  ripristina.

py-LAMP gestisce i server e i siti. Editor, Git, client per i database e
trasferimento dei file sono compito degli altri programmi della suite, per
esempio py-VSCodium, py-Git, py-HeidiSQL e py-WinSCP.

## Versioni

| | Incluse | Da installare con un clic |
|---|---|---|
| Apache | 2.4 | |
| PHP | 8.4 | dalla 5.6 alla 8.6 |
| MariaDB | 11.8 | 10.11, 11.4, 12.3 e 13.1 |
| MySQL | | 8.0, 8.4 e 9.7 |
| Mailpit | 1.35 | |
| Redis | 8.12, con l'estensione per PHP dalla 7.4 alla 8.6 | |

Le versioni aggiuntive arrivano dai siti ufficiali e si controllano con la loro
impronta SHA-256. PHP precedente alla 7.4 non si collega a MySQL 8.4 o
successivo: in quel caso py-LAMP lo dice e non cambia nulla.

## Come si usa

1. Avvia `py-LAMP.exe` e premi **Avvia i server**.
2. **Nuovo sito** oppure **Importa**.
3. **Apri** mostra il sito nel browser. Il pulsante `⋯` ha la cartella, il
   terminale, i dati del database, HTTPS, la copia, il nome, il backup e
   l'eliminazione; nei siti con un `composer.json` anche `composer install` e
   `composer update`, nei Laravel **Crea le tabelle**.
   Se a un sito manca la cartella `vendor`, al posto di **Apri** c'è **Installa**.

Con la X la finestra si nasconde e i server restano accesi: l'icona vicino
all'orologio li ferma ed esce. Prima di togliere la chiavetta usa **Esci**.

Se la porta 80 o la 3306 è occupata, py-LAMP dice da quale programma e ne
propone un'altra.

### Mailpit e Redis

Si accendono e si spengono con la loro casella, accanto ai server o nel menu
dell'icona vicino all'orologio. **Apri Mailpit** mostra i messaggi ricevuti.

Con Mailpit acceso arriva lì la posta di PHP (`mail()`), di WordPress e di
Laravel, anche se nel sito è impostato un altro server SMTP; lo stesso vale per
i Moodle creati da py-LAMP. Gli altri programmi con un proprio server SMTP
impostato vanno indirizzati a `127.0.0.1`, porta `1025`, senza password. Un
Laravel con la configurazione in cache (`config:cache`) usa quella.

Redis risponde a `127.0.0.1`, porta `6379`, ed è uno solo per tutti i siti:
dai a ogni sito un prefisso diverso. I siti ricevono indirizzo e porta nelle
variabili `REDIS_HOST` e `REDIS_PORT`.

### La prima apertura è più lenta

PHP compila le pagine la prima volta e poi le riusa, anche dopo un riavvio dei
server. Programmi grandi come Moodle alla prima apertura possono impiegare
diversi secondi.

### Importare da Laragon o XAMPP

Chiudi Laragon o XAMPP, indica la cartella e scegli i siti. Per ognuno si
copiano i file e il database, si adattano gli indirizzi nella copia e si
confrontano le righe delle tabelle con quelle di partenza. Se un sito non
riesce, gli altri proseguono. Nei WordPress si correggono anche i percorsi della
vecchia cartella rimasti nel database.

Un WordPress importato o ripristinato **non si aggiorna da solo**: resta alla
versione che aveva finché non lo aggiorni tu dalla sua bacheca. Per cambiare
usa **Aggiornamenti automatici** nel menu `⋯`. I file del sito non cambiano.

### Siti nuovi già pronti

Con **Crea già pronto all'uso** py-LAMP fa anche la procedura iniziale: si apre
direttamente il sito, nella lingua scelta. Al primo accesso l'utente è `admin` e
la password è quella del database. **Apri l'amministrazione**, nel menu `⋯`,
porta alla pagina di accesso. In **Opzioni** si scelgono i valori di partenza;
in `User\LAMP\py-LAMP.ini`, sezione `[Options]`, sono `Unattended`, `SiteLanguage`
(per esempio `it`; vuoto: inglese), `AdminUser` e `AdminEmail` (vuoto:
`admin@<sito>.localhost`).

Se qualcosa non riesce, py-LAMP lo dice e il sito resta: si finisce nel browser
con la procedura del programma.

- **Moodle**: oltre all'ultima LTS ci sono la 4.5 LTS, la 4.1 LTS e la 4.0.5, i
  passaggi per aggiornare un sito vecchio. **Laravel**: l'ultima, la 12 e la 10.
  Se servono, py-LAMP propone un altro PHP. Moodle 4.0.5 e 4.1 e Laravel 10 non
  ricevono più correzioni: solo per prove su questo PC.
- **phpBB** in italiano: scarica la traduzione da phpbb.com e mettila, senza
  estrarla, in `User\LAMP\recipes` con il nome `phpbb-it.zip`. Altrimenti il
  forum è in inglese.
- Joomla, Moodle, MediaWiki e i programmi scaricati con Composer sono i più lenti:
  la creazione può richiedere diversi minuti.

### Database e password

Il database di un sito ha il nome del sito, e c'è un utente con lo stesso nome
che può fare tutto, ma solo su quel database. Vale anche per i siti importati:
nella copia il nome, l'utente e la password si aggiornano. Se il nome è già
preso diventa `nome-1`; il nome di un utente si ferma a 32 caratteri.

La password predefinita è `1Pa$$w0rd`, uguale per tutti i siti: i database
rispondono solo a questo PC. In **Opzioni** se ne può scegliere un'altra, che
vale per i siti creati o importati da quel momento. Per cambiarla a un sito solo
usa py-HeidiSQL (utente `root`, senza password) e poi scrivila nel file di
configurazione del sito.

### HTTPS

**Usa HTTPS**, nel menu `⋯`, passa un sito a `https://nome.localhost`: cambiano
anche gli indirizzi nel sito e chi apre quello con `http://` arriva a quello
nuovo. Togliendo la spunta torna tutto come prima. La porta è la 443, si cambia
nelle Opzioni e si apre solo se un sito la usa.

Il browser avvisa che il sito non è sicuro finché Windows non riconosce il
certificato di py-LAMP: si fa dalle Opzioni, con **Fai riconoscere il certificato
a Windows**, senza essere amministratore, e con lo stesso pulsante si toglie. Vale
per l'utente di Windows che lo fa: su un altro PC si ripete, e da un PC non tuo
toglilo prima di andartene. Il certificato nasce in ogni suite, in
`User\LAMP\cert`, ed è valido solo per gli indirizzi `.localhost`: non può
servire a imitare un sito di Internet.

### Duplicare e rinominare

**Duplica** fa una copia indipendente del sito, con un altro nome: l'originale
non cambia. **Rinomina** cambia l'indirizzo, la cartella, il database e il suo
utente; se qualcosa non riesce il sito resta com'era. In un sito con più database
si copia o si rinomina solo il principale. In MediaWiki gli indirizzi scritti
nelle pagine restano quelli di prima.

### Backup, ripristino, eliminazione

**Backup sito**, nel menu `⋯`, crea uno zip con i file (`www`),
i dati (`data`), il database (`db`) e le versioni di PHP e SQL. **Ripristina
sito da backup**, accanto a **Importa**, lo rimette a posto: può avere un altro nome,
e gli indirizzi si aggiornano. Lo zip contiene anche la configurazione del sito
con le sue password: non darlo a chi non deve vederle. La prima volta si propone
`Documents\LAMP`, poi l'ultima cartella usata.

**Elimina** chiede se fare prima il backup: se il backup non riesce non elimina
nulla. Poi manda i file e i dati nel Cestino. Il database si elimina solo con
la sua casella, e si recupera soltanto da un backup. Se un altro programma sta
usando la cartella del sito, py-LAMP dice quale e non elimina nulla.

### Terminale

**Apri il terminale** apre Git Bash di py-Git nella cartella del sito, con il
suo PHP, Composer e il client del suo database già pronti; anche Node, se nella
suite c'è py-NodeJS.

## Dove sono i dati

| Cartella di `py-PortaPack` | Contenuto |
|---|---|
| `Bin\LAMP` | programma, versioni incluse e versioni scaricate |
| `User\LAMP` | impostazioni, log |
| `User\LAMP\www\<sito>` | i file dei siti |
| `User\LAMP\data\<sito>` | i dati che un programma tiene fuori dal sito, come Moodle |
| `User\LAMP\db\<motore>\<sito>` | i database |
| `User\LAMP\cert` | i certificati per HTTPS: non darli a nessuno |
| `User\LAMP\mailpit`, `redis` | i messaggi ricevuti e i dati di Redis |
| `User\LAMP\cache` | PHP già compilato: si può cancellare a server fermi |
| `User\LAMP\recipes` | le ricette aggiunte da te per i nuovi siti |

Un aggiornamento sostituisce solo i file del pacchetto in `Bin\LAMP`: le versioni
scaricate, i siti e i database restano.

## Limiti della 1.1

- Serve a lavorare sul proprio PC, non a pubblicare siti: niente accesso dalla
  rete.
- I siti da compilare (Jekyll, npm...) si importano, ma la compilazione si fa
  con i loro strumenti.
- Gli indirizzi `nome.localhost` li riconoscono i browser. Un programma che non
  li conosce può usare `127.0.0.1` con l'intestazione `Host`.

## Compilare

I sorgenti sono in `py-LAMP\source\` di
[py-Software](https://github.com/pyportapack/py-Software). Lì `build.bat`, con
Python 3.14 a 64 bit, prepara la cartella `LAMP`; gli zip
ufficiali da scaricare e le loro impronte sono in `tools\bin.ini`. Test:
`python -m unittest`. Il launcher si compila a parte, come gli altri di
py-Software.

## Licenza

GNU GPL v3 o successiva. Di Daniele Lolli (UncleDan) feat. Claude Code. I
programmi inclusi hanno le loro licenze: vedi [LICENZE.txt](LICENZE.txt).
py-LAMP non è un prodotto di Laragon né di XAMPP.
