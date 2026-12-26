# YNA SSD Scrubber

[English](README.md)

Recupera i file di un vecchio disco Windows e ne fa un catalogo da consultare nel browser,
con un report che dice dove e quando sono state scattate le foto e cosa c'è scritto sui cartelli.
È un solo `.exe`, senza niente da installare, per Windows 10 e 11 a 64 bit, in italiano e in inglese.

**Non cancella mai nulla.** Nonostante il nome, il vecchio disco viene solo letto.

![Il catalogo, con dati inventati](docs/catalog.jpg)

![Il report delle foto con la mappa offline, con dati inventati](docs/photos.jpg)

## Come si usa

1. Scarica `YNA-SSD-Scrubber.exe` dall'[ultima versione](../../releases/latest).
   Il file non è firmato, quindi Windows può mostrare "PC protetto da Windows": scegli
   *Ulteriori informazioni*, poi *Esegui comunque*. Se un antivirus lo blocca, in
   `YNA-SSD-Scrubber-folder.zip` c'è lo stesso programma in forma di cartella.
2. Collega il vecchio disco. Se Windows propone di formattarlo o inizializzarlo, rispondi **no**.
   Se è bloccato da BitLocker, aprilo da Esplora file con la chiave di ripristino, che di
   solito è salvata nell'[account Microsoft](https://account.microsoft.com/devices/recoverykey) usato
   su quel PC. Senza la chiave i dati non si possono leggere.
3. Avvia il programma, scegli la lingua e poi l'opzione 1.
4. Scegli il vecchio disco. L'elenco mostra il modello e di chi è il Windows. Tutte le sue
   partizioni vengono lette insieme.
5. Scegli come portare via i file:
   - **così come sono**, su una chiavetta o un disco esterno;
   - **compressi**, in pacchetti da circa 500 MB, 5 GB o 20 GB con una password generata, da portare
     su chiavetta o caricare online. Puoi fissare un limite totale, per esempio 50 GB.

Per aprire i pacchetti avvia lo stesso programma e scegli l'opzione 2, oppure usa 7-Zip.

**Hai poco spazio?** Ogni pacchetto si apre da solo, in una cartella sua e con la sua pagina: ne
scarichi uno, lo guardi, lo cancelli e passi al successivo. Parti dal pacchetto 00: il suo catalogo
dice in quale pacchetto è ogni file. Per aprire un pacchetto serve circa il doppio del suo spazio.
Un file più grande della misura scelta ha un pacchetto tutto suo.

Con l'opzione 3 crei il report delle foto di qualsiasi cartella.
Il programma non carica nulla online da solo.

## Collegare un SSD a un altro PC

- Con un adattatore USB-SATA lo colleghi a qualsiasi PC acceso, anche se la porta SATA è rotta.
- Dentro il PC, collegalo a computer spento. Se all'accensione parte il vecchio Windows, spegni e
  scegli l'altro disco dal BIOS.
- Se il PC non è tuo, salva su una chiavetta e non lasciarci copie dei tuoi dati.

## Con il limite di spazio

Il programma salva una sola volta i file doppi. Se non ci sta tutto, ti fa scegliere tra compressione
veloce e massima, che sui documenti è circa 4 volte più lenta. Foto e video sono già compressi e si
riducono poco. Se non ci sta tutto entrano prima documenti e foto, poi il resto; i video
per ultimi. Quello che resta fuori è elencato nel catalogo come "non copiato".

## Cosa non fa

- Non legge, non decifra e non copia gli archivi di password e i cookie di browser e Thunderbird. Elenca siti e nomi utente, così sai
  quali account recuperare.
- Non recupera i file già tolti dal cestino.
- Non prende tutto da `AppData`: solo browser, note adesive, Thunderbird, Outlook, backup iPhone e
  mondi Minecraft.
- Il report conosce il luogo solo delle foto che contengono le coordinate. Le città lette sui cartelli
  sono indicate come citazioni, non come luogo dello scatto.
- I nomi dei file nei pacchetti si vedono anche senza password; il contenuto no.

Usalo solo su dischi tuoi o con il permesso del proprietario.

Per i dettagli tecnici, i test e la compilazione vedi il [README in inglese](README.md).
Nomi dei luoghi: [GeoNames](https://www.geonames.org), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Licenza [MIT](LICENSE).
