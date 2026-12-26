# YNA SSD Scrubber

[English](README.md)

Recupera i file di un vecchio disco Windows e ne fa un catalogo da consultare nel browser.
È un solo `.exe`, senza niente da installare, in italiano e in inglese.

**Non cancella mai nulla.** Nonostante il nome, il vecchio disco viene solo letto.

![Il catalogo, con dati inventati](docs/catalog.jpg)

## Come si usa

1. Scarica `YNA-SSD-Scrubber.exe` dall'[ultima versione](../../releases/latest).
   Il file non è firmato, quindi Windows può mostrare "PC protetto da Windows": scegli
   *Ulteriori informazioni*, poi *Esegui comunque*.
2. Collega il vecchio disco. Se Windows propone di formattarlo o inizializzarlo, rispondi **no**.
   Se è bloccato da BitLocker, aprilo da Esplora file con la chiave di ripristino.
3. Avvia il programma, scegli la lingua e poi l'opzione 1.
4. Scegli il vecchio disco. L'elenco mostra di chi è il Windows su ogni disco.
5. Scegli come portare via i file:
   - **così come sono**, su una chiavetta o un disco esterno;
   - **compressi**, in pacchetti da circa 2 GB con una password generata, da portare su chiavetta
     o caricare online. Puoi fissare un limite, per esempio 50 GB.

Per aprire i pacchetti avvia lo stesso programma e scegli l'opzione 2, oppure usa 7-Zip.
Il programma non carica nulla online da solo.

## Collegare un SSD a un altro PC

- Con un adattatore USB-SATA lo colleghi a qualsiasi PC acceso, anche se la porta SATA è rotta.
- Dentro il PC, collegalo a computer spento. Se all'accensione parte il vecchio Windows, spegni e
  scegli l'altro disco dal BIOS.
- Se il PC non è tuo, salva su una chiavetta e non lasciarci copie dei tuoi dati.

## Con il limite di spazio

Il programma usa la compressione massima e salva una sola volta i file doppi. Foto e video sono già
compressi e si riducono poco. Se non ci sta tutto entrano prima documenti e foto, poi il resto; i video
per ultimi. Quello che resta fuori è elencato nel catalogo come "non copiato".

## Cosa non fa

- Non legge, non decifra e non copia password salvate e cookie. Elenca siti e nomi utente, così sai
  quali account recuperare.
- Non recupera i file già tolti dal cestino.
- Non prende tutto da `AppData`: solo browser, note adesive, Thunderbird, Outlook, backup iPhone e
  mondi Minecraft.
- I nomi dei file nei pacchetti si vedono anche senza password; il contenuto no.

Usalo solo su dischi tuoi o con il permesso del proprietario.

Per i dettagli tecnici, i test e la compilazione vedi il [README in inglese](README.md). Licenza [MIT](LICENSE).
