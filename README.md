# Squeeze: documentazione

[ 🇮🇹 Italiano ](README.md) · [ 🇬🇧 English ](README_EN.md) · [ 📘 Documentazione Tecnica ](TECHNICAL.md)

Strumento da terminale (PowerShell su Windows, Python su Linux) per **ridurre le dimensioni di video, foto e audio** di fotocamere come DJI Osmo Action e Sony Alpha, **senza differenze visibili rispetto all'originale** e conservando i metadati che le librerie permettono di conservare.

Documento riferito a `squeeze.ps1` e `squeeze.py` (video DJI/Sony, foto JPEG e conversione/aggregazione audio con focus su Opus + M4A/AAC/MP3), aggiornato a novembre 2026.

## Indice

1. [Panoramica](#1-panoramica)
2. [Requisiti e installazione](#2-requisiti-e-installazione)
3. [Guida rapida (primo utilizzo)](#3-guida-rapida-primo-utilizzo)
4. [Il menu, voce per voce](#4-il-menu-voce-per-voce)
5. [Impostazioni e file di configurazione](#5-impostazioni-e-file-di-configurazione)
6. [Come scegliere la qualità](#6-come-scegliere-la-qualità)
7. [Cosa viene conservato e cosa si perde](#7-cosa-viene-conservato-e-cosa-si-perde)
8. [Output, log e stati](#8-output-log-e-stati)
9. [Documentazione tecnica](#9-documentazione-tecnica) ([approfondimento completo in TECHNICAL.md](TECHNICAL.md))
10. [Risoluzione dei problemi](#10-risoluzione-dei-problemi)
11. [Limiti noti e stato dei test](#11-limiti-noti-e-stato-dei-test)
12. [FAQ](#12-faq)
13. [Personalizzare lo script](#13-personalizzare-lo-script)
14. [Glossario](#14-glossario)
15. [Licenza](#15-licenza)

---

## 1. Panoramica

### Cosa fa

| Tipo di file | Cosa succede | Come si controlla la qualità |
|---|---|---|
| **Video** (`.mp4`, `.mov`) | Ricodificati in HEVC (H.265) con la GPU NVIDIA (NVENC), GPU Intel (Quick Sync) o con la CPU (x265). Risoluzione e fps restano uguali. | **VMAF** (0-100) confrontando output e originale |
| **Upload YouTube** (`[15]`) | Carica in blocco i video compressi (`out`) o sorgenti su YouTube tramite `youtubeuploader` con template titolo/descrizione, privacy, playlist e resume. | Log CSV `youtube_uploads.csv` con Video ID e URL |
| **Foto** (`.jpg`, `.jpeg`) | Ricodificate come JPEG a qualità inferiore, stessa risoluzione e stesso sottocampionamento del colore. | **SSIM** (0-1) + confronto dei metadati |
| **Audio** (`.flac`, `.wav`, `.mp3`, `.aiff`, `.m4a`, `.aac`, `.ogg`, `.wma`, `.ape`, `.alac`, `.opus`) | Convertiti con focus principale su **Opus** (VBR, riscrittura nativa pagina Ogg `OpusTags` con artisti multipli separati) oppure **M4A** (AAC), **AAC** (`.aac`) o **MP3** (`libmp3lame`). Supporta sia struttura **mirror** sia aggregazione automatica **Artista/Album** (*musNav*: compilation in `Various Artists/`, multi-disco in `Disc N/`, copertina `cover.jpeg`). | Nessuna misura: Opus/AAC/MP3 al bitrate scelto |

### Principi di funzionamento

- **Gli originali sono protetti di default (eliminazione opzionale).** Video e foto vanno nella cartella `out`, l'audio in `opus` (o `m4a`/`aac`/`mp3` in base al formato scelto). Se attivi l'opzione *Elimina originali* (`[O]` in Impostazioni o dalle opzioni rapide audio), il file sorgente viene eliminato **solo** dopo che il corrispondente file convertito è stato creato e verificato con successo.
- **La qualità viene misurata, non presunta.** Se un file scende sotto la soglia, viene ricodificato in automatico a qualità più alta.
- **Niente file a metà.** Ogni file viene scritto con estensione `.part` e rinominato solo a lavoro finito.
- **È riprendibile (anche nelle verifiche).** Il log CSV viene scritto riga per riga man mano che ogni file termina: se interrompi e rilanci (con `Sovrascrivi` disattivato), i file già pronti e già verificati in un log precedente non vengono né ricodificati né riverificati (e puoi comunque forzare una riesecuzione completa premendo `r` al prompt di avvio).

### Risultati di riferimento (dai test reali)

| Sorgente | File | Prima | Dopo | Risparmio |
|---|---|---|---|---|
| DJI Osmo Action 4 (4K-ish, 2688x1512, HEVC 10-bit) | 3 clip | 147,1 MB | 64,5 MB | 56% |
| Sony Alpha (1080p50, AVC 8-bit, audio PCM) | 3 clip | 456 MB | 102,7 MB | 77% |

Il risparmio dipende molto dal contenuto: scene scure, rumorose o molto dettagliate comprimono meno.

---

## 2. Requisiti e installazione

### 2.1 Requisiti

| Componente | Obbligatorio per | Note |
|---|---|---|
| **Windows 10/11** | script `.ps1` | Usa `squeeze.ps1` con PowerShell 5.1+ |
| **Linux (Fedora 44)** | script `.py` | Usa `squeeze.py` con Python 3.9+ |
| **ffmpeg + ffprobe** (build *full*) | video e audio | Servono i componenti `libx265`, `libvmaf`, `libopus` (più `aac`/`libmp3lame` per M4A/AAC/MP3) e (per la GPU) `hevc_nvenc` e/o `hevc_qsv` |
| **GPU NVIDIA (GeForce RTX 3000/4000)** + driver | video su GPU NVIDIA | Opzionale. Encoder NVENC (`hevc_nvenc`) con preset ad altissima qualità (`p7`, multipass fullres, spatial/temporal AQ) |
| **GPU Intel con Quick Sync** + driver | video su GPU Intel | Opzionale (ma consigliata). Su Windows usa D3D11, su Linux `/dev/dri/renderD128` |
| **ImageMagick 7** (comando `magick`) | foto | Deve avere la metrica `SSIM` |
| **exiftool** | opzionale | Rende molto più preciso il confronto dei metadati delle foto |
| **youtubeuploader** (`porjo/youtubeuploader`) | opzionale (voce `[15]`) | Singolo binario Go (Windows `.exe` / Linux `amd64`/`arm64`) per caricare video su YouTube via OAuth2. Se assente, le altre funzioni di Squeeze restano attive |

Puoi usare solo la parte video, solo la parte foto o solo la parte audio: le funzioni che mancano di dipendenze si disattivano da sole.

### 2.2 Installazione (Windows)

**Passo 1. Installa le dipendenze** (da PowerShell):

```powershell
winget install Gyan.FFmpeg
winget install ImageMagick.ImageMagick
winget install OliverBetz.ExifTool
```

Durante l'installazione di ImageMagick lascia spuntata l'opzione per aggiungere `magick` al PATH.

**Passo 2. Avvia lo script.** 
Metti `squeeze.ps1` in una cartella, sbloccalo con `Unblock-File` se necessario, poi avvialo:
```powershell
powershell -ExecutionPolicy Bypass -File "squeeze.ps1"
```

*(Opzionale, per `[15]` Upload YouTube)*: scarica `youtubeuploader_*_Windows_amd64.zip` dalle [Releases di porjo/youtubeuploader](https://github.com/porjo/youtubeuploader/releases) e metti `youtubeuploader.exe` (insieme al tuo `client_secrets.json`) nella sottocartella portatile `youtube\` dentro `tools\` (già esclusa da `.gitignore`).

> Se modifichi lo script PS1 a mano, salvalo come **UTF-8 con BOM** per preservare gli accenti su PowerShell 5.1.

### 2.3 Installazione (Linux - Fedora 44)

**Passo 1. Installa i pacchetti tramite RPM Fusion** (serve per HEVC e libvmaf):

```bash
sudo dnf install https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$(rpm -E %fedora).noarch.rpm
sudo dnf install ffmpeg intel-media-driver ImageMagick perl-Image-ExifTool
```
*Nota: `intel-media-driver` abilita il supporto Quick Sync (iHD) tramite VA-API per le iGPU Arrow Lake / Intel Arc 140T. Per NVIDIA installare i driver proprietari `akmod-nvidia` con supporto NVENC.*

**Passo 2. Avvia lo script.**
Avvia semplicemente la versione Python, che non ha dipendenze PIP esterne (usa solo librerie standard):
```bash
chmod +x squeeze.py
./squeeze.py
```

*(Opzionale, per `[15]` Upload YouTube su Fedora)*: scarica `youtubeuploader_*_Linux_amd64.tar.gz` (o `arm64`) dalle [Releases di porjo/youtubeuploader](https://github.com/porjo/youtubeuploader/releases), estrai il binario `youtubeuploader` in `youtube/` dentro `tools/` (oppure in `/usr/local/bin/youtubeuploader`) e rendilo eseguibile (`chmod +x youtube/youtubeuploader`). Lo script lo rileva automaticamente.

---

## 3. Guida rapida (primo utilizzo)

Workflow consigliato, la prima volta che usi lo strumento su una nuova fotocamera:

1. **Avvia lo script** e controlla il box riepilogativo in alto: `Encoder` mostrerà il badge verde *GPU NVENC* (se hai una scheda NVIDIA), *GPU QSV* (se hai una GPU Intel) oppure il badge giallo *CPU x265*; `VMAF` e `Foto` mostreranno i rispettivi badge di stato.
2. **`[1]` Scegli cartella.** Premi Invio per aprire il selettore grafico cartelle nativo di sistema (oppure trascina la cartella o incollane il percorso).
3. **`[2]` Analizza.** Controlla codec, risoluzione, bitrate (video) e qualità stimata (foto). Serve a capire cosa stai per comprimere.
4. **Prova su pochi file.** Per i video puoi usare **`[11]`** (test comparativo su uno spezzone/clip con diversi valori CQ/CRF) oppure comprimere 2-3 clip con `[4]`. Per le foto usa `[9]` (test su una foto).
5. **Guarda i file di output a occhio.** In particolare i clip scuri, i cieli e le scene con molto movimento. Le metriche non vedono tutto (vedi [6.4](#64-limiti-delle-metriche)).
6. **Imposta i valori scelti** in `[6]` (o parti dal preset *Archivio*).
7. **Lancia sul lotto vero** con `[4]` (video) e/o `[7]` (foto).
8. **Controlla il riepilogo.** I file elencati in *DA CONTROLLARE* vanno esaminati: tieni l'originale per quelli.
9. **Cancella gli originali solo dopo** aver controllato a campione i risultati.

---

## 4. Il menu, voce per voce

```
╭──────────────────────────────────────────────────────────────────────────────╮
│                       S Q U E E Z E   •   Media Compressor                   │
│                  Video HEVC (NVENC/QSV/x265) • Foto • Audio                  │
├──────────────────────────────────────────────────────────────────────────────┤
│ Cartella   : [DIR]            C:\Media\Progetto                              │
│ Encoder    : [GPU NVENC]      NVIDIA NVENC (CQ 24, preset p7)                │
│ VMAF       : [OK]             Soglia 96 • Retry auto SI (1 frame ogni 5)     │
│ LUT        : [OFF]            Nessuna LUT attiva (usa [13] per DJI D-Log M)  │
│ Foto       : [OK]             ImageMagick (Q90, SSIM 0.990, exiftool)        │
│ Audio      : [OPUS]           Opus 160 kb/s • mirror • Cover SI              │
│ YouTube    : [OK]             youtubeuploader v1.25.5 (private, sorgente auto│
├──────────────────────────────────────────────────────────────────────────────┤
│   CARTELLA E ANALISI                                                         │
│    [1] Scegli cartella sorgente (trascina o premi Invio per sfogliare)       │
│    [2] Analizza cartella (elenco video, foto e libreria audio)               │
│    [14] Rinomina file in massa (prefisso/suffisso, data auto, undo)          │
│   VIDEO (HEVC + VMAF + LUT)                                                  │
│    [3] Comprimi VIDEO (solo compressione)                                    │
│    [4] Comprimi VIDEO + verifica VMAF + retry auto              *consigliato │
│    [5] Solo verifica VIDEO (output già presenti)                             │
│    [11] Test qualità su un VIDEO (confronto di più valori CQ/CRF)            │
│    [12] Master colorato (applica LUT alta qualità, cartella colored)         │
│    [13] Gestisci LUT 3D .cube (attiva/disattiva o scegli file)               │
│    [15] Carica VIDEO su YouTube (youtubeuploader, log + resume)              │
│   FOTO (JPEG + SSIM)                                                         │
│    [7] Comprimi FOTO JPEG (+ verifica SSIM e metadati + retry)               │
│    [8] Solo verifica FOTO (output già presenti)                              │
│    [9] Test qualità su una FOTO (confronto di più valori Q)                  │
│   AUDIO (Opus focus • M4A / AAC / MP3 • aggregazione musNav)                 │
│    [10] Converti / aggrega AUDIO (Opus/M4A/AAC/MP3, tag, cover, Artista/Alb) │
│   SISTEMA                                                                    │
│    [6] Impostazioni                                    [0] Salva ed esci     │
╰──────────────────────────────────────────────────────────────────────────────╯
```

| Voce | Cosa fa | Note |
|---|---|---|
| **1** | Imposta la cartella sorgente. | Viene ricordata alla prossima apertura. Accetta il trascinamento o, premendo Invio a vuoto, apre la finestra di dialogo grafica nativa (FolderBrowserDialog su Windows / Zenity, Kdialog o Tkinter su Linux). |
| **2** | Elenca i file trovati con i loro parametri. | Non modifica nulla. Mostra profilo colore (`Trc`) dei video, qualità foto e metadati della libreria audio (codec, kHz, durata, Artista, Album, copertina). |
| **14** | **Rinomina file in massa** nella cartella sorgente. | Aggiunge prefisso (**head**) e/o suffisso (**tail**) con segnaposto data automatici (es. `Croatia {{data}} - `), sincronizza i sidecar (`.SRT`/`.XML`/`.XMP`), mostra anteprima *dry-run* e supporta **Undo (`[U]`)**. |
| **3** | Comprime i video senza verificare. | Più veloce, ma senza garanzia di qualità. |
| **4** | Comprime, misura il VMAF e ricodifica da solo i file sotto soglia. | La modalità normale. Mostra la barra di avanzamento dinamica. Un output già presente viene verificato, non rifatto. |
| **5** | Misura il VMAF di output già esistenti. | Utile per controllare file fatti in altro modo. |
| **11** | Test qualità su uno spezzone/clip video con più valori CQ/CRF. | Confronta dimensioni, percentuale di risparmio, bitrate e VMAF senza scrivere in `out`. Se è attiva una LUT 3D, la applica sia all'output sia al riferimento VMAF. |
| **12** | **Master colorato** (applica LUT 3D ad alta qualità). | Esporta i clip colorati in `<sorgente>\colored` (`MasterQsvQuality` / `MasterNvencCq` / `MasterX265Crf`, default `16`/`16`/`14`), senza scartare i file più grandi dell'originale. Prima dell'avvio puoi premere `[v]` per attivare/disattivare la verifica VMAF. |
| **13** | Gestione **LUT 3D** (`.cube` / `.3dl`). | Scansiona la cartella `luts\` accanto allo script e la cartella sorgente, permette di scegliere un `.cube` (es. DJI D-Log M → Rec.709) e di attivare/disattivare la LUT globalmente. |
| **15** | **Carica VIDEO su YouTube** (batch + resume). | Sottomenu dedicato basato su `porjo/youtubeuploader`. Carica i video da `OutDir` o `SourceDir`, espande template titolo/descrizione, imposta privacy/playlist/banda, salva `youtube_uploads.csv` con Video ID e URL e salta automaticamente i file già caricati. |
| **6** | Menu impostazioni. | Vedi [sezione 5](#5-impostazioni-e-file-di-configurazione). |
| **7** | Comprime le foto JPEG, poi SSIM + metadati + retry. | Salta le foto già compresse almeno quanto il target. |
| **8** | Verifica SSIM e metadati di output foto già esistenti. | |
| **9** | Comprime **una** foto a più qualità e mostra dimensione, SSIM e metadati. | Usa una cartella temporanea che viene poi cancellata. Non scrive in `out`. |
| **10** | Converte e organizza i file audio in **Opus** (focus principale) o **M4A** / **AAC** / **MP3**, in modalità *mirror* o *Artista/Album* (*musNav*), con anteprima *dry-run*, tag e `cover.jpeg`. | Vedi [7.3](#73-audio-opus-m4a-aac-mp3-e-aggregazione-musnav). |
| **0** | Salva la configurazione ed esce. | |

Prima di ogni lotto lo script mostra un riepilogo (numero file, encoder, qualità, cartella di output) e chiede **conferma** (`s`/`n`; per l'audio anche `m` per modificare al volo formato, bitrate, organizzazione, cartella ed eliminazione originali).

---

## 5. Impostazioni e file di configurazione

### 5.1 Menu impostazioni (`[6]`)

| Tasto | Impostazione | Default | Intervallo | Significato |
|---|---|---|---|---|
| `1` | Encoder | `auto` | auto / nvenc / qsv / x265 | `auto` prova in cascata: NVENC -> QSV -> x265 |
| `2` | Qualità NVENC (CQ) | 24 | 10-40 | Più basso = qualità più alta e file più grande |
| `3` | Preset NVENC | `p7` | p1...p7 | `p1` (più veloce) ... `p7` (massima qualità HQ) |
| `4` | Qualità QSV (`global_quality`) | 24 | 10-40 | Più basso = qualità più alta e file più grande |
| `5` | Qualità x265 (CRF) | 20 | 10-35 | Idem per x265 su CPU |
| `6` | Preset x265 | `medium` | ultrafast...slower | Più lento = file un po' più piccolo |
| `7` | Soglia VMAF | 96 | 80-99 | Sotto, il video viene rifatto |
| `8` | Precisione VMAF | 5 | 1-30 | Analizza 1 frame ogni N (1 = tutti, lentissimo) |
| `9` | Retry automatico | SI (max 2) | 1-5 tentativi | Rifà i file sotto soglia a qualità più alta |
| `T` | LUT 3D (`.cube`) | OFF | ON / OFF | Apre il gestore LUT (`[13]`) per attivare, disattivare o cambiare file `.cube`/`.3dl` |
| `U` | Interpolazione LUT | `tetrahedral` | tetrahedral / trilinear / pyramid / prism / nearest | `tetrahedral` è lo standard consigliato per LUT 10-bit senza artefatti sulle sfumature |
| `V` | Qualità Master LUT | QSV 16 / NVENC 16 / x265 14 | 10-24 | Qualità usata dalla voce `[12] Master colorato` per tenere un master fedele in `colored` |
| `W` | Verifica VMAF Master | SI | SI/NO | Attiva o disattiva la verifica VMAF nella voce `[12]` (modificabile anche al volo con `[v]` prima dell'avvio) |
| `X` | Output 10-bit (8→10) | SI | SI/NO | Codifica i sorgenti 8-bit (notturni, Sony A6100, GoPro, Pixel SDR) in HEVC 10-bit (`main10`) per ridurre il banding |
| `Y` | Modello VMAF 4K auto | SI | SI/NO | Sui video ≥ 4K (3840px+) usa automaticamente `vmaf_4k_v0.6.1` (con fallback a `vmaf_v0.6.1` se assente) |
| `Z` | VMAF rapido a finestre | SI | SI/NO | Sui video `> 45s` misura 3 finestre da 10s (15%, 50%, 85%) invece dell'intero file |
| `G` | Qualità foto (JPEG) | 90 | 50-98 | Qualità di partenza per `magick -quality` |
| `H` | Soglia SSIM foto | 0.990 | 0.95-0.9999 | Sotto, la foto viene rifatta a Q più alta |
| `I` | JPEG progressivo | SI | SI/NO | File un po' più piccoli; compatibile con i browser e i social |
| `J` | Verifica foto | SI | SI/NO | SSIM + confronto metadati |
| `C` | Audio video | `auto` | auto / copy / aac | `auto`: PCM diventa AAC, il resto resta in copia |
| `D` | Bitrate AAC video | 320 | 128-512 kb/s | Usato solo quando l'audio dei video viene convertito |
| `Q` | Formato audio (`[10]`) | `opus` | opus / m4a / aac / mp3 | Focus principale su `opus` (`libopus`); opzionali `m4a` (AAC in MP4), `aac` (ADTS) e `mp3` (`libmp3lame`) |
| `K` | Bitrate audio (`[10]`) | 160 | 32-512 kb/s | Bitrate della conversione audio (`[10]`, VBR per Opus) |
| `R` | Organizzazione audio | `mirror` | mirror / artist_album | `mirror` replica le sottocartelle; `artist_album` aggrega in `Artista/Album/NN - Titolo.ext` (*musNav*) |
| `L` | Copertina audio | SI | SI/NO | Estrae/copia `cover.jpeg` in ogni cartella album di destinazione |
| `A` | Includi sottocartelle | NO | SI/NO | Ricorsivo; mantiene la struttura in `out` (o scansiona l'intera libreria audio) |
| `B` | Sovrascrivi output | NO | SI/NO | Se NO, i file già presenti nell'output non vengono rifatti |
| `O` | Elimina originali | NO | SI/NO | Se SI, elimina il file sorgente **solo** dopo conversione riuscita (`OK`) |
| `M` | Conserva date file | SI | SI/NO | Copia data di creazione e modifica sull'output |
| `N` | Cartella output | `<sorgente>\out` | percorso | Vuoto = default |
| `E` | xvYCC → bt709 (Sony) | SI | SI/NO | Cambia solo l'etichetta del colore, non i pixel |
| `F` | Copia XML/SRT/XMP | SI | SI/NO | Copia i file affiancati al video/foto |
| `P` | Preset rapidi | | | Vedi sotto |

### 5.2 Preset rapidi (`P`)

| Preset | NVENC CQ | QSV | x265 CRF | Soglia VMAF | Foto Q | Soglia SSIM |
|---|---|---|---|---|---|---|
| **Sicuro** | 21 | 21 | 18 | 97 | 93 | 0.993 |
| **Archivio** (consigliato) | 24 | 24 | 20 | 96 | 90 | 0.990 |
| **Compatto** | 27 | 27 | 22 | 95 | 85 | 0.985 |

I preset non toccano le altre impostazioni (audio, sottocartelle, ecc.).

### 5.3 File `squeeze.config.json`

Viene creato accanto allo script e riscritto a ogni modifica. Puoi editarlo a mano (con lo script chiuso). Chiavi e valori di default:

```json
{
  "SourceDir": "",
  "OutDir": "",
  "Recurse": false,
  "Encoder": "auto",
  "NvencCq": 24,
  "NvencPreset": "p7",
  "QsvQuality": 24,
  "X265Crf": 20,
  "X265Preset": "medium",
  "VmafThreshold": 96,
  "VmafSubsample": 5,
  "VmafAuto4k": true,
  "VmafFastSample": true,
  "AutoRetry": true,
  "MaxRetries": 2,
  "Overwrite": false,
  "DeleteOriginals": false,
  "PreserveDates": true,
  "Force10Bit": true,
  "AudioMode": "auto",
  "AacBitrate": 320,
  "NormalizeXvYCC": true,
  "CopySidecars": true,
  "SidecarExts": [".xml", ".srt", ".xmp"],
  "PhotoQuality": 90,
  "PhotoSsim": 0.99,
  "PhotoProgressive": true,
  "PhotoVerify": true,
  "PhotoExtensions": [".jpg", ".jpeg"],
  "Extensions": [".mp4", ".mov"],
  "LutEnabled": false,
  "LutPath": "",
  "LutInterp": "tetrahedral",
  "MasterNvencCq": 16,
  "MasterQsvQuality": 16,
  "MasterX265Crf": 14,
  "MasterVerify": true,
  "AudioFormat": "opus",
  "AudioLayout": "mirror",
  "AudioOutDir": "",
  "AudioFallbackArtist": "Unknown",
  "AudioFallbackAlbum": "Unknown",
  "OpusBitrate": 160,
  "OpusCover": true,
  "OpusExtensions": [".wav", ".flac", ".mp3", ".aiff", ".aif", ".m4a", ".aac", ".ogg", ".oga", ".wma", ".ape", ".alac", ".opus"],
  "OpusCoverNames": ["cover", "folder", "front", "album", "albumart", "albumcover"],
  "OpusCoverExts": [".jpg", ".jpeg", ".png"],
  "RenameHead": "",
  "RenameTail": "",
  "RenameDayCutoffHour": 0,
  "YtUploaderPath": "",
  "YtSecretsPath": "",
  "YtTokenPath": "",
  "YtPrivacy": "private",
  "YtTitleTemplate": "{nome}",
  "YtDescription": "{nome}",
  "YtPlaylistId": "",
  "YtRateLimitKbps": 0,
  "YtDelaySec": 5,
  "YtNotify": false,
  "YtSourceMode": "auto"
}
```

`Extensions`, `PhotoExtensions`, `SidecarExts`, `OpusExtensions`, `OpusCoverNames` e `OpusCoverExts` si cambiano solo da qui. Per tornare ai default, elimina il file.

> **Migrazione automatica.** Se accanto allo script esiste ancora `dji-compress.config.json` (o un `squeeze.config.json` con le sole 2 estensioni `.wav`/`.flac`), le impostazioni vengono migrate automaticamente includendo tutte le 13 estensioni audio supportate.

---

## 6. Come scegliere la qualità

### 6.1 Video

La scala `CQ` (NVENC), `global_quality` (QSV) e `CRF` (x265) **non sono identiche tra loro**: i numeri hanno comportamenti e scale leggermente differenti a seconda dell'architettura dell'encoder, sebbene NVENC CQ e QSV global_quality si attestino su intervalli pratici comparabili. Esempio misurato su un clip DJI di 8 secondi (originale 45,3 MiB, 43,6 Mbps):

| QSV `global_quality` | Dimensione | Risparmio | VMAF |
|---|---|---|---|
| 21 | 18,8 MiB | -59% | 99,73 |
| 24 | 12,1 MiB | -73% | 98,78 |
| 27 | 7,8 MiB | -83% | 96,68 |
| 30 | 5,2 MiB | -89% | 93,20 |
| 33 | 3,5 MiB | -92% | 87,07 |

Regole pratiche per il VMAF:

- **Sopra circa 95**: differenza di solito impercettibile.
- **97-98 o più**: quasi indistinguibile anche in confronto affiancato.
- **Sotto 93-94**: la differenza può diventare visibile.

Consigli:

- **Archivio** (NVENC CQ 24 / QSV 24, soglia 96) è un eccellente punto di partenza.
- **NVENC CQ 27 (o QSV 27) con retry attivo** massimizza il risparmio: i clip facili restano leggeri a 27, quelli complessi vengono ricodificati a 24 o 21 in automatico.
- Un clip che viene ricodificato dal retry di solito ha poca luce, rumore o molto dettaglio: guardalo a occhio.

### 6.2 Test rapido video ([11])

Se vuoi testare l'encoder e i valori di qualità prima di avviare un intero lotto, usa la voce **`[11] Test qualità su un VIDEO`**. Permette di:
1. Scegliere uno dei video presenti nella cartella sorgente.
2. Scegliere se testare l'intero clip o uno spezzone breve (es. 10 secondi a partire da un offset desiderato, molto veloce per test iterativi).
3. Specificare una serie di valori di qualità da confrontare (es. `21, 24, 27, 30` per NVENC/QSV o `18, 20, 22` per x265).
4. Generare una tabella riassuntiva con dimensione, risparmio %, bitrate risultante, punteggio VMAF e velocità di codifica (fps).
I file generati sono temporanei e vengono cancellati al termine del test senza toccare la cartella `out`.

### 6.3 Foto

Il test `[9]` mostra una tabella come questa (valori di esempio, non reali):

```
Quality   MB  Risparmio  SSIM    Metadati
     85  3.1  60%        0.9890  OK (118)
     90  4.2  46%        0.9930  OK (118)
     95  7.0  10%        0.9985  OK (118)
```

Scegli la **qualità più bassa con SSIM sopra la tua soglia e metadati OK**, poi impostala in `[6]` → `G` e la soglia in `H`.

- Le soglie di default (Q90 / SSIM 0.990) **non sono calibrate su foto reali**: fai il test su una tua foto.
- Le foto già salvate a una qualità pari o inferiore al target vengono **saltate** (`GIA COMPRESSA`): ricomprimerle aggiungerebbe solo perdita. Per forzarle abbassa la qualità in `G`.
- Ricomprimere un JPEG è **sempre** una perdita tecnica, anche se non si vede. Se vuoi zero perdita, serve un ottimizzatore lossless (es. `jpegtran`), che questo strumento non include.

### 6.4 Limiti delle metriche

VMAF e SSIM sono **medie** e non vedono bene alcuni difetti localizzati: *banding* nei cieli, rumore nelle zone scure, piccoli dettagli. Per questo conviene controllare a occhio almeno un file scuro e uno con molto movimento prima di cancellare gli originali.

---

## 7. Cosa viene conservato e cosa si perde

### 7.1 Video

| Elemento | Esito |
|---|---|
| Risoluzione, frame rate, rotazione, VFR | Risoluzione e frame rate invariati (VFR preservato con `-fps_mode passthrough`; la rotazione verticale 90°/270° e la risoluzione nativa restano intatte grazie a `-noautorotate`) |
| Profondità bit (8-bit / 10-bit) | I sorgenti 10-bit restano 10-bit (`main10`); con `[X] Output 10-bit` attivo (default) anche i sorgenti 8-bit vengono codificati in `main10` per ridurre il *banding* su notturni, ombre e cieli |
| Audio AAC (DJI) | **Copiato identico** |
| Audio PCM (Sony) | Convertito in **AAC 320 kb/s** (modalità `auto`); `copy` lo lascia identico |
| Data di creazione, GPS e tag generali del file | Conservati (`-map_metadata 0` + `use_metadata_tags`, incluse coordinate GPS `location` / ISO6709) |
| Date del file (creazione/modifica) | Copiate sull'output |
| Tag colore (primari, trasferimento, matrice, range) | Copiati dall'originale. Eccezione: *xvYCC* → *bt709* (opzione `E`, solo etichetta) |
| Traccia timecode QuickTime (DJI) | Osservata nell'output nei test con DJI |
| File affiancati `.XML`, `.SRT`, `.XMP` | Copiati in `out` |
| **Tracce dati DJI** (`djmd`, `dbgi`) | **Persi**: il muxer MP4 di ffmpeg non le accetta |
| **Metadati Sony `rtmd`** (ISO, otturatore, diaframma frame per frame) | **Persi** |
| Copertina JPEG incorporata | Non copiata (si prende solo il video vero) |

Se ti servono i dati giroscopio (per Gyroflow) o i metadati Sony per un clip, **tieni l'originale** di quel clip.

#### Recupero colore D-Log / D-Log M con LUT 3D (`.cube`)

Le action cam e i droni DJI (es. **Osmo Action 4**, Osmo Pocket 3, Air 3, Mavic 3) in modalità **D-Log M 10-bit** registrano un profilo logaritmico piatto per preservare le alte luci (neve, cielo, controluce) e ottenere immagini molto comprimibili, ma i colori risultano sbiaditi se visti direttamente.

1. **Dove scaricare la LUT:** scarica la LUT ufficiale `.cube` per il tuo modello da [https://www.dji.com/it/lut](https://www.dji.com/it/lut) (per Osmo Action 4: *D-Log M to Rec.709*) e copiala nella cartella **`luts/`** accanto a `squeeze.ps1`/`squeeze.py` (oppure selezionala da `[13]`).
2. **Come attivarla:** usa **`[13] Gestisci LUT 3D .cube`** nel menu principale (o `[T]` nelle Impostazioni). Quando è attiva, il badge **`LUT : [ATTIVA]`** appare in giallo nel menu così non rischi di applicarla per errore a clip già Rec.709/Normal. Inoltre, prima di avviare `[3]`/`[4]` su un lotto, Squeeze mostra un avviso se la LUT è attiva (permette di disattivarla al volo premendo **`[l]`**) e segnala eventuali sorgenti 8-bit o HDR, poiché il D-Log M di DJI ha tag `bt709` (10-bit) identici al profilo Normal.
3. **Due flussi possibili (evita la doppia ricodifica):**
   - **Colora + Comprimi in un solo passaggio (`[4]` con LUT attiva, *consigliato*):** applica la LUT direttamente durante la compressione verso `out/` — **una sola ricodifica** invece di passare da `[12]` e poi `[4]`, zero perdita generazionale intermedia, e il **VMAF confronta il video compresso contro l'originale già passato nella stessa LUT**, misurando solo l'eventuale degrado di compressione. Se in futuro vorrai fare color grading manuale su alcune clip, conserva gli originali D-Log M.
   - **Master colorato alta qualità (`[12]`):** applica la LUT a qualità quasi trasparente (`MasterQsvQuality 16` / `MasterNvencCq 16` / `MasterX265Crf 14`, modificabili con `[V]`) e salva in `colored/`, senza mai scartare un output più grande dell'originale D-Log (utile come file finale pronto all'uso, non per poi ricomprimerlo con `[4]`).
4. **Pipeline 10-bit e Intel Quick Sync (Core Ultra 7 255H):** Squeeze converte il flusso decodificato a `gbrp10le` con matrice/range espliciti (`scale=in_color_matrix=bt709:in_range=tv:flags=accurate_rnd+full_chroma_int`), applica `lut3d` con interpolazione **`tetrahedral`** (ottimale per evitare banding su neve e cieli), riconverte in 10-bit `p010le` per **`hevc_qsv`** (`-preset veryslow`) e imposta i tag VUI `bt709`/`tv` sul file finale.

### 7.2 Foto

| Elemento | Esito |
|---|---|
| Risoluzione | Invariata |
| Sottocampionamento del colore (es. 4:2:2) | Mantenuto uguale all'originale |
| EXIF, ICC, XMP, IPTC | Conservati da ImageMagick (nessuno `-strip`) |
| Verifica metadati | Con **exiftool**: confronto di tutti i tag; senza: solo i tag EXIF letti da ImageMagick |
| Date del file | Copiate sull'output |
| **Anteprima MPF** (immagine 1920x1080 incorporata dalle Sony) | **Persa** |
| MakerNote Sony | Non verificato su file reali Sony: guarda la colonna *Metadati* nel test `[9]` |

### 7.3 Audio (Opus, M4A, AAC, MP3 e aggregazione musNav)

La voce `[10]` integra nativamente le funzionalità di **musNav** insieme al riscrittore binario di commenti Ogg di Squeeze:

- **Formati sorgente supportati (13 estensioni):** `.flac`, `.wav`, `.mp3`, `.aiff`, `.aif`, `.m4a`, `.aac`, `.ogg`, `.oga`, `.wma`, `.ape`, `.alac`, `.opus` (i sorgenti `.opus` vengono saltati automaticamente quando il formato target è `opus`).
- **Formato di output (`[Q]` in Impostazioni o `m` prima del lotto):**
  - **Opus (`.opus`, focus principale, default):** contenitore Ogg, codec `libopus` VBR (`-vbr on -application audio`), cartella predefinita `<sorgente>\opus`.
  - **M4A (`.m4a`):** contenitore MP4/M4A (`-f ipod -movflags +faststart`), codec `aac`, cartella predefinita `<sorgente>\m4a`.
  - **AAC (`.aac`):** flusso ADTS (`-f adts -write_id3v2 1`), codec `aac`, cartella predefinita `<sorgente>\aac`.
  - **MP3 (`.mp3`):** codec `libmp3lame` (`-id3v2_version 3`), cartella predefinita `<sorgente>\mp3`.
- **Organizzazione delle cartelle (`[R]` in Impostazioni o `m` prima del lotto):**
  - **`mirror` (Specchia cartelle, default):** replica fedelmente l'albero delle sottocartelle sorgenti dentro la cartella di output (`<sorgente>\<out>\<percorso_relativo>.ext`).
  - **`artist_album` (Aggrega per Artista/Album, stile *musNav*):** organizza automaticamente i brani in `<sorgente>\<out>\<Artista>\<Album>\<NN - Titolo>.ext`:
    - **Compilation (`Various Artists`):** se il tag `compilation` è attivo (`1`/`true`/`yes`) o `ALBUMARTIST` vale `Various Artists` / `VA` / `Artisti Vari`, l'album viene raggruppato sotto `Various Artists\<Album>\`.
    - **Multi-disco (`Disc N`):** se un album contiene più dischi (o `DISCNUMBER > 1`), le tracce vengono suddivise automaticamente in sottocartelle `Disc 1`, `Disc 2`, ecc.
    - **Fallback interattivo:** se alcune tracce sono prive di tag Artista o Album, prima di partire viene chiesto il nome della cartella di fallback (default `Unknown`).
    - **Collisioni:** eventuali omonimie di percorso vengono risolte aggiungendo `(2)`, `(3)`, ecc.
- **Riepilogo libreria e anteprima *dry-run*:** prima di avviare la conversione `[10]`, Squeeze mostra il riepilogo della libreria (numero tracce, durata totale, codec/bit depth, frequenze di campionamento, conteggio artisti/album/compilation, copertine) e l'anteprima *dry-run* `sorgente -> destinazione` dei primi 12 file. Premendo `m` al prompt di conferma puoi cambiare al volo formato, bitrate, modalità `mirror`/`artist_album`, cartella di output ed eliminazione degli originali.

**Metadati.**

| Elemento | Esito |
|---|---|
| Tag FLAC (commenti Vorbis: `TITLE`, `ALBUM`, `DATE`, `GENRE`, `TRACKNUMBER`, ecc.) | Copiati identici (nome e valore) |
| Tag WAV (chunk RIFF `LIST/INFO`: `IART`, `INAM`, `IPRD`, ...) + altri formati (`ffprobe`) | Copiati con i nomi standard (`ARTIST`, `TITLE`, `ALBUM`, ...) |
| **Artisti multipli in Opus** (più commenti `ARTIST` o `ARTIST` con `;`) | Conservati come **tag `ARTIST` separati** nella pagina `OpusTags` |
| Tag in M4A / AAC / MP3 | Trasferiti tramite `-map_metadata 0 -map_metadata:s:a 0:s:a` (MP4 / ID3v2.3) |
| Copertina incorporata (`METADATA_BLOCK_PICTURE`/`COVERART`/`attached_pic`) | Esclusa dal flusso audio (`-vn`) e salvata come file `cover.jpeg` nella cartella album |

> **Perché non basta ffmpeg da solo per Opus:** ffmpeg unisce più tag `ARTIST` in un unico campo e non sa scrivere tag duplicati. Per questo, quando il formato è Opus, lo script riscrive a mano l'header dei commenti Ogg (`OpusTags`, ricalcolando i CRC-32 delle pagine), così gli artisti multipli restano separati.

**Copertina (`cover.jpeg`).** Con `L` attivo, per ogni cartella di destinazione elaborata:

1. se il file audio sorgente ha una **copertina incorporata** (JPEG/PNG/WebP), la estrae come `cover.jpeg` (copia diretta dello stream se già MJPEG, ricodifica JPEG `-q:v 2` se PNG/WebP);
2. altrimenti cerca nella cartella sorgente un'immagine (`cover`, `folder`, `front`, `album`, `albumart`, `albumcover` con estensione `.jpg`/`.jpeg`/`.png`, o qualsiasi altra immagine nella cartella): copia direttamente i `.jpg`/`.jpeg` e converte i `.png` in `cover.jpeg`;
3. se nella cartella di destinazione esiste già una copertina e `Sovrascrivi` è disattivato, non viene riscritta.

### 7.4 Rinomina massiva nella cartella sorgente (`[14]`)

La voce **`[14]`** permette di aggiungere un prefisso (**Head**) e/o un suffisso (**Tail**, prima dell'estensione) ai file presenti nella cartella sorgente, sia per una singola giornata sia per un'intera scheda SD multi-giorno.

- **Selezione file:** scegli al volo su cosa operare (`[1]` Video, `[2]` Foto, `[3]` Video + Foto, `[4]` Audio, `[5]` Tutti i file). Le cartelle di output (`out`, `colored`, `opus`, `m4a`, `aac`, `mp3`) e i log CSV vengono sempre esclusi.
- **Segnaposto dinamici per la data:**
  - `{data}` → `8 ago 2026` (`{data0}` → `08 ago 2026`, `{mese}` → `ago`)
  - `{YYYY-MM-DD}` → `2026-08-08`, `{DD-MM-YYYY}` → `08-08-2026`, `{YYYYMMDD}` → `20260808`
  - `{YYYY}`, `{MM}`, `{DD}`, `{D}`, `{HH-mm}`, `{HHmmss}`
  - `{n}`, `{nn}`, `{nnn}` → contatore progressivo del lotto (`1`, `01`, `001`)
  - **Graffe letterali:** vengono sostituiti solo i segnaposto noti; scrivendo `Croatia {{data}} - ` ottieni esattamente `Croatia {8 ago 2026} - DJI_20260808141011_0145_D.MP4`.
- **Rilevamento data a cascata:**
  1. **Nome file** (es. `DJI_20260808141011_...`, `VID_...`, `IMG_...`, `PXL_...`, `YYYY-MM-DD_HH-MM-SS`);
  2. **Metadati interni** (solo se il nome non ha data, es. Sony `C0070.MP4` / `DSC01234.JPG`): `ffprobe` (`creation_time`) per i video, `exiftool` o `magick` (`DateTimeOriginal`) per le foto;
  3. **Fallback:** data di modifica del file.
- **Ora cambio giorno (`RenameDayCutoffHour`):** modificabile al volo in anteprima con `[g]` (default `0` = mezzanotte). Impostando es. `4`, le clip girate dopo la mezzanotte (tra `00:00` e `03:59`) vengono assegnate al giorno precedente.
- **Sicurezza, sidecar e Undo:**
  - I file sidecar affiancati (`.SRT`, `.XML`, `.XMP`, es. `C0070M01.XML`) vengono rinominati in sincrono con il file principale;
  - Se un file inizia già con lo stesso prefisso (o termina con lo stesso suffisso), viene marcato `GIA RINOMINATO` e saltato;
  - Prima di applicare mostra sempre l'anteprima *dry-run* con il riepilogo per giorno e il controllo collisioni;
  - Ogni lotto salvato scrive un record in `<sorgente>/.squeeze_rename_undo.json`, ripristinabile in qualsiasi momento da `[14]` → **`[U]` Annulla ultima rinomina**.

### 7.5 Upload su YouTube (`[15]`)

La voce **`[15]`** integra il caricamento batch su YouTube usando **`porjo/youtubeuploader`** (singolo binario Go multipiattaforma per Windows e Linux/Fedora, senza dipendenze Python o runtime aggiuntivi).

#### Cartella portatile `tools/youtube/` e sicurezza Git
Per rendere la cartella `tools` facilmente trasportabile tra PC Windows e Fedora senza committare segreti su GitHub:
- Metti il binario (`youtubeuploader.exe` su Windows, `youtubeuploader` con `chmod +x` su Fedora) e il file `client_secrets.json` dentro **`<cartella script>/youtube/`**.
- Il file `.gitignore` del repository esclude automaticamente `youtube/`, `client_secrets.json`, `request.token`, `youtubeuploader`, `youtubeuploader.exe`, `squeeze.config.json` e `youtube_uploads.csv`.
- Ordine di ricerca automatica (comunque sovrascrivibile da `[C]` nel sottomenu `[15]`):
  - **Binario:** `YtUploaderPath` → `tools/youtube/` → `tools/` → `PATH` → fallback locale (`C:\Users\thoma\Videos\uploader\youtubeuploader.exe` su Windows, `/usr/local/bin/youtubeuploader` o `~/.local/bin/youtubeuploader` su Linux).
  - **Secrets:** `YtSecretsPath` → `tools/youtube/client_secrets.json` → `tools/client_secrets.json` → cartella del binario → `~/.config/youtubeuploader/client_secrets.json`.
  - **Token:** `YtTokenPath` → `request.token` nella stessa cartella di `client_secrets.json` (o `tools/youtube/request.token`).

#### Setup iniziale Google Cloud Console (OAuth2)
Se le vecchie credenziali sono scadute o parti da zero:
1. Apri la [Google Cloud Console](https://console.cloud.google.com/) e crea un nuovo progetto (es. `squeeze-youtube-uploader`).
2. Vai in **APIs & Services → Enable APIs and Services**, cerca **YouTube Data API v3** e attivala.
3. Configura **OAuth Consent Screen** (`Google Auth Platform → Audience`): aggiungi il tuo account Google/YouTube tra i **Test users**.
4. Vai in **Credentials → Create Credentials → OAuth client ID**, scegli **Web application** e aggiungi tra gli *Authorized redirect URIs*:
   `http://localhost:8080/oauth2callback`
5. Scarica il JSON del client OAuth e salvalo come `tools/youtube/client_secrets.json`.
6. Al primo upload lanciato da `[15]`, `youtubeuploader` aprirà il browser su `localhost:8080/oauth2callback`, ti farà autorizzare il canale e salverà il token in `request.token`.

> **Aggiornamenti YouTube Data API v3 (2026):**
> - **Quota dedicata (giugno 2026):** `videos.insert` dispone di un bucket separato da **100 upload al giorno** (1 unità per upload), non più limitato a ~6 video/giorno sul pool generico da 10.000 unità.
> - **Visibilità pubblica/non in elenco (novembre 2026):** Google ha rimosso il blocco che forzava a `private` i video caricati da progetti API non verificati. Ora puoi caricare anche `unlisted` o `public` da progetti personali senza audit di conformità.
> - **Scadenza token in stato Testing:** se il progetto Google Cloud rimane in stato *Testing*, il refresh token può scadere dopo 7 giorni (`invalid_grant`). Nel sottomenu `[15]` basta premere **`[X]`** per eliminare `request.token` e rifare il login al volo.

#### Funzionalità di `[15]`
- **Sorgente configurabile (`[S]`):** `auto` (usa `OutDir` se contiene video compressi, altrimenti `SourceDir`), `out` (solo `OutDir`) o `source` (solo `SourceDir`, escludendo automaticamente `out`, `colored`, `opus`, ecc.).
- **Template titolo (`[T]`) e descrizione (`[D]`):** supportano `{nome}` (nome file senza estensione), `{file}` (nome completo) e tutti i segnaposto data/contatore di `[14]` (`{data}`, `{YYYY-MM-DD}`, `{nn}`, ecc. — es. `Bivacco {{data}} - {nome}`).
- **Opzioni API:** privacy (`private`/`unlisted`/`public`), uno o più ID playlist separati da virgola (`[L]`), limite banda in Kbps (`[B]`), pausa tra upload in secondi (`[W]`), notifica iscritti (`[N]`, disattivata di default in batch).
- **Log e ripresa automatica (`youtube_uploads.csv`):** al termine di ogni file caricato, Squeeze estrae Video ID e URL (`https://youtu.be/<id>`) tramite `-metaJSONout` e li salva nella cartella sorgente del lotto (`youtube_uploads.csv`). Rilanciando `[15]`, i file con esito `OK` vengono saltati automaticamente (puoi forzare il re-upload con `[F]`).

> **Nota sull'alternativa futura:** la chiamata a `youtubeuploader` è isolata in un'unica funzione wrapper (`Invoke-YouTubeUpload` / `invoke_youtube_upload`). Se in futuro volessi migrare a un altro tool CLI moderno come **`eat-pray-ai/yutu`**, basterebbe aggiornare quella sola funzione lasciando intatti TUI, template, configurazione e log CSV.

---

## 8. Output, log e stati

### 8.1 Dove finiscono i file

- Cartella di output video/foto: `<sorgente>\out` (cambiabile con `N`).
- Cartella di output **Master colorato (`[12]`)**: `<sorgente>\colored` (oppure `<OutDir>\colored` se `OutDir` è impostata).
- Cartella **LUT**: `<cartella script>\luts` (dove collocare i file `.cube`/`.3dl` scaricati da DJI).
- Cartella di output **audio**: `<sorgente>\opus` (oppure `m4a`, `aac`, `mp3` in base al formato scelto, personalizzabile dalle opzioni rapide `m` o con `AudioOutDir` in `squeeze.config.json`).
- Con **sottocartelle** attive (`A`), la struttura viene replicata in `out` (e nella cartella audio in modalità `mirror`, oppure riorganizzata per `Artista/Album` in modalità `artist_album`).
- I file nelle cartelle di output (`out`, `colored`, `opus`, `m4a`, `aac`, `mp3`) **non** vengono rielaborati.

### 8.2 Log CSV incrementale e ripresa automatica

Durante l'elaborazione viene creato nella cartella di output e **aggiornato riga per riga al termine di ogni singolo file**:

- `log_video_AAAAMMGG_HHMMSS.csv`
- `log_photo_AAAAMMGG_HHMMSS.csv`
- `log_audio_AAAAMMGG_HHMMSS.csv`

Colonne video: `File, InMB, OutMB, Saved, Quality, VMAF, Audio, Status`. Colonne foto: `File, InMB, OutMB, Saved, Quality, SSIM, Meta, Status`. Colonne audio: `File, InMB, OutMB, Saved, Formato, Bitrate, Tags, Cover, Status`. `Saved` è la percentuale risparmiata; `Tags` è il numero di tag scritti, `Cover` l'esito della copertina (`copiata`/`estratta`/`convertita`/`presente`/`-`).

Se il lotto viene interrotto (volontariamente con `Ctrl+C` o per un blocco imprevisto), il log parziale rimane comunque salvato fino all'ultimo file completato. Alla riapertura con `Sovrascrivi` disattivato, Squeeze legge automaticamente i log precedenti nella cartella di output:

- i file già verificati (con dimensioni `InMB`/`OutMB` invariate e metrica `VMAF` o `SSIM`+`Meta` presente) **saltano sia la ricodifica sia la verifica**, rivalutando lo stato rispetto alla soglia attuale (`OK (da log)`, `SOTTO SOGLIA (da log)`, `CONTROLLA METADATI (da log)`);
- i file precedentemente scartati come `SALTATO: output piu grande` alla stessa qualità target non vengono ricodificati invano (`SALTATO: output piu grande (da log)`);
- i file non verificati (es. `COMPRESSO (non verificato)`), in errore (`ERRORE ...`, `VMAF non letto`) o con dimensioni cambiate vengono regolarmente elaborati/verificati;
- nel riepilogo pre-lotto viene indicato quanti file saranno ripresi dai log precedenti e puoi premere **`r`** per ignorare i log e rieseguire tutto da zero (oppure attivare `Sovrascrivi` in `[6]`).

### 8.3 Stati

| Stato | Significato | Cosa fare |
|---|---|---|
| `OK` | Conversione/verifica completata con successo | Nulla |
| `OK (da log)` | File già presente e già verificato in un log precedente (verifica saltata) | Nulla (premi `r` al prompt per riverificare) |
| `OK (orig. eliminato)` | Conversione riuscita e file sorgente rimosso (`DeleteOriginals` attivo) | Nulla |
| `COMPRESSO (non verificato)` | Fatto senza verifica | Verifica con `[5]`/`[8]` se serve |
| `MASTER COLORATO (non verificato)` | Master colorato `[12]` completato senza verifica VMAF (disattivata in `[W]`/`[v]` o `libvmaf` assente) | Controlla visivamente il file in `colored` |
| `SOTTO SOGLIA` / `SOTTO SOGLIA (da log)` | Anche dopo i retry (o dal log precedente), qualità sotto la soglia attuale | Tieni l'originale o alza la qualità |
| `CONTROLLA METADATI` / `... (da log)` | Foto: mancano tag rispetto all'originale | Tieni l'originale |
| `SALTATO: output piu grande` / `... (da log)` | Video/Foto: l'output pesava più dell'originale: scartato | Il file era già molto compresso |
| `GIA COMPRESSA (Q~N)` | Foto già a qualità ≤ target | Abbassa la qualità in `G` per forzare |
| `ESISTENTE` | Output già presente (con `Sovrascrivi` disattivato) | Attiva `Sovrascrivi` (`B`) per rifarlo |
| `MANCA OUTPUT` | In verifica: nessun output corrispondente | Comprimi prima il file |
| `VMAF non letto` / `SSIM non letto` | La misura non ha restituito un numero | Vedi [sezione 10](#10-risoluzione-dei-problemi) |
| `VERIFICA DISATTIVATA` | Foto: verifica spenta in `J` | Riattivala |
| `ERRORE ...` | ffmpeg/magick falliti o file non leggibile | Controlla il file con `[2]` |

Nelle modalità `[4]`, `[5]`, `[7]`, `[8]` e `[12]` (con VMAF attiva), un output **già presente** non viene ricodificato e, se già verificato in un log precedente con dimensioni invariate, **non viene nemmeno riverificato**; se invece non risulta ancora verificato (es. compresso prima con `[3]`), viene verificato normalmente (il retry parte solo per i file codificati in quella esecuzione).

La conversione audio `[10]` non ha verifica di qualità: gli stati sono `OK` (o `OK (orig. eliminato)` se `DeleteOriginals` è attivo), `ESISTENTE` e `ERRORE ffmpeg`.

---

## 9. Documentazione tecnica

> 📘 Per una trattazione approfondita sull'architettura interna, la matematica del CRC-32 Ogg, la scala di fallback degli encoder e la preservazione del campionamento croma, consulta la **[Guida Tecnica Approfondita (TECHNICAL.md)](TECHNICAL.md)** (o in inglese: **[TECHNICAL_EN.md](TECHNICAL_EN.md)**).

### 9.1 Struttura del codice

Un solo file `.ps1` (o `.py` su Linux), organizzato in sezioni:

| Sezione | Funzioni principali |
|---|---|
| Configurazione | `Import-Config`, `Save-Config` (JSON accanto allo script) |
| Utilità e TUI | `Write-BoxTop`, `Write-BoxLine`, `Write-BoxBadgedLine`, `Write-CenteredProgress`, `Read-BoxPrompt`, `Read-Default`, `Read-IntRange`, `Get-OutDir`, `Get-OpusDir`, `Get-AudioFormatSpec`, `Remove-SourceFile` |
| Controllo strumenti | `Test-Tools`, `Resolve-Encoder`, `Test-AudioEncoderAvailable` |
| Analisi | `Get-VideoInfo`, `Get-ColorArgs`, `Test-AudioToAac`, `Get-MediaFiles`, `Copy-Sidecars` |
| Video | `Invoke-Encode`, `Measure-Vmaf`, `Invoke-VideoJob` |
| Foto | `Get-PhotoInfo`, `Invoke-PhotoEncode`, `Measure-Ssim`, `Test-PhotoMetadata`, `Invoke-PhotoJob` |
| Audio | `Get-AudioInfo`, `Plan-AudioOutputs`, `Get-ArtistAlbumPath`, `Get-FlacComments`, `Get-RiffInfoComments`, `Get-OpusComments`, `Set-OpusTags`, `Write-FolderCover`, `Set-AudioCover`, `Invoke-AudioJob` |
| Lotti e Menu | `Start-Batch`, `Show-Scan`, `Show-VideoTest`, `Show-PhotoTest`, `Select-Folder`, `Show-SettingsMenu`, `Show-MainMenu` |

### 9.2 Rilevamento degli strumenti (`Test-Tools`)

1. Cerca `ffmpeg` e `ffprobe` nel PATH.
2. Cerca `magick` nel PATH; se manca prova `C:\Program Files\ImageMagick*\magick.exe`.
3. Se non trova **nessuno** dei due gruppi, esce con errore.
4. Legge gli encoder (`hevc_nvenc`, `hevc_qsv`, `libx265`, `libopus`, `libmp3lame`, `aac`) e i filtri (`libvmaf`) di ffmpeg.
5. **Prova reale di NVENC**: codifica 0,2 secondi di un colore fisso in formato 10-bit con `hevc_nvenc -profile:v main10`. Se il comando fallisce (es. driver NVIDIA non presente o GPU non compatibile), disattiva NVENC.
6. **Prova reale di QSV**: codifica 0,2 secondi con `hevc_qsv`. Conta il risultato reale dell'esecuzione, non solo la presenza nel PATH.
7. Controlla se ImageMagick elenca la metrica `SSIM` e se esiste `exiftool`.

### 9.3 Pipeline video (`Invoke-VideoJob`)

1. `ffprobe` legge codec, formato pixel, risoluzione, fps, tag colore, codec e canali audio.
2. Scelta della qualità di partenza (NVENC CQ, QSV o CRF).
3. Se l'output esiste e `Sovrascrivi` è spento: niente ricodifica.
4. Codifica in `<file>.part`, poi `Move-Item` sul nome finale solo se ffmpeg termina con codice 0.
5. In modalità verifica: VMAF contro l'originale; se sotto soglia e il retry è attivo, ricodifica con qualità più alta (**retry adattivo**: se lo scarto `soglia - VMAF >= 3` salta subito di **2 step**, es. `24 → 18` su QSV/NVENC, evitando il passaggio intermedio):
   - **NVENC**: -3 CQ per step (-6 se salto adattivo), minimo 14.
   - **QSV**: -3 per step (-6 se salto adattivo), minimo 15.
   - **x265**: -2 CRF per step (-4 se salto adattivo), minimo 12.
6. Se l'output pesa quanto o più dell'originale, viene eliminato.
7. Copia di date file e file affiancati.

**Comando ffmpeg equivalente (NVIDIA NVENC, sorgente 10 bit, preset HQ):**

```powershell
ffmpeg -hide_banner -loglevel error -stats -y `
  -hwaccel cuda -hwaccel_output_format cuda -noautorotate -i INPUT.MP4 `
  -map 0:V:0 -map 0:a? -dn -map_metadata 0 `
  -c:v hevc_nvenc -profile:v main10 -preset p7 -tune hq -multipass fullres `
  -rc vbr -cq 24 -b:v 0 -bf 3 -b_ref_mode middle -rc-lookahead 32 -spatial-aq 1 -temporal-aq 1 `
  -fps_mode passthrough -movflags use_metadata_tags+faststart -tag:v hvc1 `
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv `
  -c:a copy -f mp4 INPUT_OUT.MP4.part
```

**Comando ffmpeg equivalente (QSV, sorgente 10 bit):**

```powershell
ffmpeg -hide_banner -loglevel error -stats -y `
  -hwaccel qsv -hwaccel_output_format qsv -noautorotate -i INPUT.MP4 `
  -map 0:V:0 -map 0:a? -dn -map_metadata 0 `
  -c:v hevc_qsv -profile:v main10 -preset veryslow -global_quality 24 `
  -fps_mode passthrough -movflags use_metadata_tags+faststart -tag:v hvc1 `
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv `
  -c:a copy -f mp4 INPUT_OUT.MP4.part
```

**Opzioni importanti:**

| Opzione | Perché c'è |
|---|---|
| `-noautorotate` | Evita che ffmpeg ruoti/scarti il tag `Rotation` sui video verticali (es. Action 4, Pixel, GoPro): conserva risoluzione nativa e orientamento |
| `-fps_mode passthrough` | Preserva i timestamp variabili (VFR) degli smartphone senza duplicare/scartare fotogrammi |
| `-map 0:V:0` | Prende solo il video vero (la `V` maiuscola esclude la copertina JPEG, che sarebbe ricodificata come video) |
| `-map 0:a?` | Tutte le tracce audio; il `?` evita l'errore sui clip senza audio |
| `-dn` | Esclude le tracce dati proprietarie, che il muxer MP4 rifiuta (errore "codec none") |
| `-map_metadata 0` + `use_metadata_tags` | Conserva i tag globali (data, modello, coordinate GPS) |
| `-tag:v hvc1` | Compatibilità con Apple e molti player |
| `faststart` | Sposta l'indice all'inizio: partenza più rapida in streaming |
| tag colore | Letti da `ffprobe` e copiati, **non** forzati: D-Log e HLG restano corretti |

**Percorsi di codifica NVENC (fallback a 3 livelli):**

1. Livello 1: decodifica CUDA completa in GPU (`-hwaccel cuda -hwaccel_output_format cuda`) con opzioni avanzate HQ (`-bf 3`, `-b_ref_mode middle`, `-multipass fullres`, `-spatial-aq 1`, `-temporal-aq 1`, `-rc-lookahead 32`). Se il clip è 4:2:2/4:4:4 o viene promosso da 8-bit a 10-bit (`Force10Bit`), questo livello viene saltato.
2. Livello 2: decodifica software su CPU + `-vf format=p010le` (o `format=nv12`) e codifica NVENC HQ su GPU.
3. Livello 3: decodifica software e codifica NVENC senza filtri AQ/B-frame avanzati (safe mode per build o schede con limitazioni).

**Percorsi di codifica QSV (fallback a 3 livelli):**

1. Decodifica e codifica interamente su GPU (`-hwaccel qsv -hwaccel_output_format qsv`). Saltato se la sorgente è 4:2:2/4:4:4 o se viene convertita da 8-bit a 10-bit (`Force10Bit`).
2. Decodifica software + `-vf format=p010le` (10 bit) o `format=nv12` (8 bit) e codifica QSV (`-preset veryslow`).
3. Fallback sicuro senza `-preset veryslow` se la GPU/driver non lo supporta.

**x265:** `-c:v libx265 -preset <preset> -crf <N> -pix_fmt <formato> -x265-params log-level=error`. Usa `yuv420p10le` se la sorgente è 10-bit o `Force10Bit` è attivo (4:2:2/4:4:4 → 4:2:0).

**Audio (`Test-AudioToAac`):** in modalità `auto` converte in AAC solo se il codec inizia per `pcm` e i canali sono 1, 2 o 6; altrimenti copia. Con `aac` converte sempre (stessa limitazione sui canali); con `copy` non converte mai. Comando usato: `-c:a aac -b:a <N>k`.

**Contenitore:** `.mov` → `-f mov`, tutto il resto `-f mp4`.

### 9.4 Misura VMAF (`Measure-Vmaf`)

```powershell
ffmpeg -hide_banner -nostats -noautorotate -i COMPRESSO -noautorotate -i ORIGINALE `
  -lavfi "[0:v:0][1:v:0]libvmaf=n_threads=<core>:n_subsample=<N>" -an -sn -dn -f null -
```

- Primo input = compresso (*distorted*), secondo = originale (*reference*).
- `-noautorotate` garantisce che compresso e originale abbiano sempre le stesse dimensioni di frame anche su clip verticali con tag `Rotation`.
- **Modello 4K automatico (`VmafAuto4k`):** per video ≥ 3840px (4K/5.3K) usa `model='version=vmaf_4k_v0.6.1'` con fallback automatico a `vmaf_v0.6.1` se non supportato.
- **VMAF rapido a finestre (`VmafFastSample`, attivo di default, disattivabile con `[Z]`):** per video di durata superiore a `45s` misura 3 finestre da `10s` (circa al 15%, 50% e 85% della clip, usando `-ss`/`-t` e `setpts=PTS-STARTPTS`) restituendone la media; sui file `<= 45s` o in `[11] Test qualità` con spezzone manuale analizza l'intera durata selezionata.
- Decodifica: con NVENC attivo prova prima `-hwaccel cuda`, altrimenti decodifica software su CPU.
- `n_subsample=5` analizza un frame ogni cinque: molto più veloce e sufficiente per individuare i file problematici.
- Supporta un parametro opzionale di durata (usato da `[11]` per test rapidi su spezzoni).

### 9.5 Pipeline foto (`Invoke-PhotoJob`)

1. `magick identify -format "%w|%h|%Q|%[jpeg:sampling-factor]"` ricava dimensioni, **qualità stimata** e sottocampionamento.
2. Se la qualità stimata è ≤ al target, la foto è saltata (`GIA COMPRESSA`).
3. Codifica:

```powershell
magick INPUT.JPG -quality 90 -sampling-factor 2x1 -interlace JPEG `
  -define jpeg:optimize-coding=true JPEG:OUTPUT.JPG.part
```

   - `-sampling-factor` esplicito: senza, ImageMagick passerebbe a 4:4:4 per qualità ≥ 90 e i file crescerebbero.
   - Nessun `-strip` e nessun `-auto-orient`: EXIF e orientamento restano come nell'originale.
   - `JPEG:` forza il formato anche sul file `.part`.
4. **SSIM**: `magick compare -metric SSIM COMPRESSA ORIGINALE null:`.
5. Se SSIM è sotto soglia e il retry è attivo: nuova codifica con Q+3 (massimo 98), fino a `MaxRetries`.
6. **Metadati** (`Test-PhotoMetadata`):
   - con `exiftool`: elenco di tutti i tag (`-a -u -G1 -s`) escludendo i gruppi `System`, `File`, `ExifTool`, `Composite`, `JFIF`, `MPF*`, `MPImage*`, `GoPro`; conta quelli dell'originale che mancano nell'output;
   - senza `exiftool`: confronta le righe `%[EXIF:*]` lette da ImageMagick (tag EXIF standard, **non** il MakerNote).
7. Dimensione, date e file affiancati come per i video.

**Nota sull'output di SSIM:** le versioni recenti di ImageMagick 7 stampano `<valore> (<distanza>)`, dove la distanza è `(1 - SSIM) / 2` (0 = identico). Lo script la converte con `SSIM = 1 - 2 × distanza`. Se la tua versione stampa un solo numero, lo usa direttamente come SSIM.

### 9.6 Pipeline audio (`Invoke-AudioJob` + `Plan-AudioOutputs`)

1. **Analisi e pianificazione (`Get-AudioInfo`, `Plan-AudioOutputs`):**
   - `ffprobe` rileva codec, sample rate, canali, bit per sample, durata, presenza di copertine incorporate (`attached_pic` / MJPEG / PNG / WebP) e tag di formato/stream normalizzati (`Normalize-TagKey` / `Get-TagValue`).
   - In modalità `mirror`, il percorso relativo viene replicato nella cartella di output cambiando l'estensione (`.opus`, `.m4a`, `.aac`, `.mp3`).
   - In modalità `artist_album`, il percorso viene costruito come `<out>\<Artista>\<Album>[\Disc N]\<NN - Titolo>.<ext>`, raggruppando le compilation sotto `Various Artists` e risolvendo eventuali collisioni con suffisso `(2)`, `(3)`, ecc.
2. **Lettura dei tag per Opus** dal file sorgente:
   - **FLAC**: parsing nativo del blocco `VORBIS_COMMENT` (vendor + elenco commenti), che conserva ordine e duplicati;
   - **WAV**: parsing nativo dei chunk `RIFF` (`LIST`→`INFO`), con mappatura delle chiavi 4 caratteri su quelle Vorbis (`IART`→`ARTIST`, `INAM`→`TITLE`, ...);
   - **Altri formati / fallback**: tag di formato e stream letti da `ffprobe`.
3. **Normalizzazione artisti** (`Get-OpusComments`): scarta i tag copertina e divide un singolo `ARTIST` che contiene `;` in più tag `ARTIST` separati.
4. **Codifica** (in `<file>.part`):

```powershell
# Opus (default):
ffmpeg -hide_banner -loglevel error -nostdin -stats -y -i INPUT.FLAC `
  -map 0:a:0 -vn -map_metadata 0 -map_metadata:s:a 0:s:a `
  -c:a libopus -b:a 160k -vbr on -application audio -f opus OUTPUT.OPUS.part

# M4A (AAC):
ffmpeg -hide_banner -loglevel error -nostdin -stats -y -i INPUT.FLAC `
  -map 0:a:0 -vn -map_metadata 0 -map_metadata:s:a 0:s:a `
  -c:a aac -b:a 160k -movflags +faststart -f ipod OUTPUT.M4A.part
```

5. **Scrittura nativa dei tag Opus** (`Set-OpusTags`): quando il target è `opus`, si legge il pacchetto `OpusTags` generato da ffmpeg (riusandone l'id venditore), si costruisce il nuovo pacchetto Vorbis comment con i nostri tag e si **sostituisce la pagina Ogg** corrispondente, ricalcolando lacing, numeri di sequenza e **CRC-32** delle pagine (polinomio `0x04C11DB7`, come da specifica Ogg). Per M4A, AAC e MP3 i tag vengono scritti direttamente dal muxer di ffmpeg (`-map_metadata 0 -map_metadata:s:a 0:s:a`).
6. **Copertina (`Write-FolderCover` / `Set-AudioCover`)**: salva `cover.jpeg` nella cartella album di destinazione dando priorità alla copertina incorporata nel brano e poi a un file immagine nella cartella sorgente (`cover`, `folder`, `front`, `album`, `albumart`, `albumcover`), copiando i JPEG direttamente e ricodificando i PNG in JPEG.

### 9.7 Sicurezza dei dati

- **Originali protetti di default.** L'eliminazione dei file sorgenti (`DeleteOriginals`, opzione `[O]`) è disattivata di default; se attivata dall'utente, `Remove-SourceFile` rimuove il file sorgente **solo** quando il file di output è stato creato con successo, ha dimensione `> 0` e lo stato del job è `OK`.
- **File parziali:** scrittura su `.part` + `finally` che lo rimuove in caso di errore o Ctrl+C. Nessun file a metà viene scambiato per completo.
- **Output più grande dell'originale (Video/Foto):** eliminato e l'originale non viene mai cancellato.
- **Prima sovrascrittura:** solo se l'opzione `Sovrascrivi` (`B`) è attiva.

### 9.8 Note sull'implementazione

- `$ErrorActionPreference = 'Continue'`: con `Stop`, PowerShell 5.1 trasforma l'output su stderr dei programmi nativi in errori bloccanti.
- Tutte le tabelle usano `Out-String -Width 220`: senza, in alcuni terminali risultavano vuote.
- I numeri vengono letti con `CultureInfo.InvariantCulture`, per evitare problemi con la virgola decimale dei sistemi italiani.
- Gli argomenti dei comandi esterni sono passati come array (splatting), così i percorsi con spazi non richiedono escaping manuale.
- Il tag `[0]` in `magick identify "file[0]"` limita la lettura al primo frame.

---

## 10. Risoluzione dei problemi

| Sintomo | Causa probabile | Soluzione |
|---|---|---|
| `ERRORE: né ffmpeg né ImageMagick trovati` | PATH non aggiornato | Chiudi e riapri il terminale; verifica con `ffmpeg -version` e `magick -version` |
| Lo script non parte / "esecuzione di script disabilitata" | Execution Policy | Avvia con `powershell -ExecutionPolicy Bypass -File ...` e usa `Unblock-File` |
| Gli accenti compaiono rovinati | Script salvato senza BOM | Salvalo come UTF-8 con BOM |
| Encoder: *x265 (CPU)* invece di QSV | QSV non disponibile | Aggiorna i driver Intel Graphics; verifica `hevc_qsv` con il Passo 2 di [2.2](#22-installazione-windows) |
| Video molto lenti (circa 2-3 fps) | Si sta usando x265 su CPU | Come sopra, oppure alza il preset a `fast`/`veryfast` |
| `VMAF: NON disponibile` | Build ffmpeg senza `libvmaf` | Installa una build *full* (gyan.dev o `Gyan.FFmpeg`) |
| `VMAF non letto` | Misura fallita (formati diversi, file corrotto) | Prova `ffmpeg -i out.mp4 -i orig.mp4 -lavfi libvmaf -f null -` a mano e guarda l'errore |
| `ERRORE ffmpeg` su DJI con errore "codec none" | Tracce dati DJI nel mux | Già gestito da `-dn`: se lo vedi, stai usando un comando manuale senza `-dn` |
| Foto: *ImageMagick NON trovato* | `magick` non nel PATH | Reinstalla con l'opzione PATH oppure installa in `C:\Program Files\ImageMagick*` |
| Foto: `SSIM non letto` | ImageMagick senza metrica SSIM o errore di lettura | `magick -list metric` deve mostrare `SSIM`; aggiorna a ImageMagick 7 recente |
| Foto: `GIA COMPRESSA` per tutte | Qualità stimata ≤ target | Abbassa la qualità in `G` (es. 85) o usa `[9]` per valutare |
| Foto: `CONTROLLA METADATI` / `MANCANO n/N` | Tag non presenti nell'output | Tieni l'originale; con `exiftool` installato vedi quali tag mancano |
| Foto: `SOTTO SOGLIA` anche dopo i retry | Foto molto dettagliata/rumorosa o soglia troppo alta | Alza `G`, abbassa `H`, o tieni l'originale |
| `SALTATO: output piu grande` | File già molto compresso | Normale: tieni l'originale |
| Tabelle vuote o storte | Terminale senza larghezza | Allarga la finestra; lo script usa già una larghezza fissa |
| Errore con file dal nome strano | Caratteri speciali nel nome | Rinominalo; `[ ]` finali nel nome file confondono ImageMagick |
| Output già presente non viene rifatto | Comportamento previsto | Attiva `Sovrascrivi` (`B`) oppure cancella l'output |
| Audio: `libopus / libmp3lame NON disponibile` | Build ffmpeg senza l'encoder richiesto | Installa una build *full* (gyan.dev o `Gyan.FFmpeg`) |
| Audio: gli artisti restano uniti | Il tag non usa `;` né più commenti `ARTIST` | La divisione avviene solo su `;` (in Opus): sistema i tag alla fonte |
| Audio: copertina assente nella cartella di output | Nessun file affiancato né picture incorporata | Aggiungi `cover.jpg` nella cartella sorgente, oppure attiva `L` |
| YouTube: `youtubeuploader` / `client_secrets.json` mancante | File assenti da `tools/youtube/` e `PATH` | Scarica il binario da `porjo/youtubeuploader`, genera `client_secrets.json` da Google Cloud e mettili in `tools/youtube/` (o usa `[C]` in `[15]`) |
| YouTube: errore `invalid_grant` / `Bad Request` OAuth | `request.token` scaduto (progetto Google Cloud in stato Testing) | Apri `[15]` → premi `[X]` per eliminare `request.token` e rifai il login nel browser |
| YouTube: errore `quotaExceeded` (403) | Raggiunto il limite giornaliero API (100 upload/giorno) | Attendi il reset della quota giornaliera; i file già caricati restano salvati in `youtube_uploads.csv` |

---

## 11. Limiti noti e stato dei test

### 11.1 Limiti

- **Tracce dati DJI e `rtmd` Sony non conservabili** con ffmpeg (vedi [7.1](#71-video)).
- **MPF Sony** perso nelle foto.
- **Solo JPEG** per le foto: RAW (`.ARW`) e HEIF non vengono toccati.
- **Output video sempre HEVC.** È ben supportato (WhatsApp e Instagram su telefoni recenti, Apple, Android), ma non posso garantire ogni app e versione. Non c'è una modalità H.264.
- **La compressione JPEG→JPEG è sempre con perdita.** Qui è controllata, ma non è lossless.
- **Un processo alla volta.** Non c'è parallelismo tra file (la GPU lavora, poi la CPU calcola VMAF/SSIM).
- **Le metriche non sono onniscienti** (vedi [6.4](#64-limiti-delle-metriche)).
- **Audio: la conversione è con perdita.** Verso Opus/M4A/AAC/MP3 il contenuto viene ricodificato.
- **La copertina non viene incorporata nel file audio** (di proposito): viene scritta come `cover.jpeg` nella cartella dell'album.
- **La divisione degli artisti multipli avviene solo in Opus** (sul separatore `;` o da più commenti `ARTIST`); non vengono interpretati altri separatori (`&`, `,`, `feat.`).
- **Audio senza verifica di qualità:** non esiste una metrica equivalente a VMAF/SSIM, quindi non c'è retry automatico.

### 11.2 Cosa è stato verificato

| Parte | Verifica |
|---|---|
| Pipeline video DJI e Sony con QSV e VMAF | Eseguita sulla macchina dell'utente (Windows, Intel Core Ultra 7 255H / Arc 140T, ffmpeg 9.0.1): risultati e log reali |
| Conversione audio PCM → AAC, 4:2:2 → 4:2:0, copia XML | Provati su clip sintetici (Linux, x265) |
| Pipeline foto (encode, sottocampionamento, progressivo, retry, metadati, SSIM, test `[9]`) | Provata su una foto **sintetica** con ImageMagick 7.1.2 su Linux |
| Parte foto su **Windows PowerShell 5.1** e su foto **reali Sony** | **Non ancora verificata** |
| Soglie foto di default (Q90, SSIM 0.990) | **Non calibrate** su foto reali |
| Decodifica GPU nella misura VMAF | Non provata (nel mio ambiente non c'è QSV); è presente un fallback in software |
| Conversione e aggregazione audio (Opus/M4A/AAC/MP3, `mirror` e `artist_album`, tag multipli, `cover.jpeg`, `DeleteOriginals`) | Provata su file audio con ffmpeg (Windows PowerShell 5.1 e Python 3.12): tag multipli separati in Opus, aggregazione Artista/Album/Various Artists/Disc N, copertina estratta/copiata, eliminazione opzionale originali |

Se qualcosa non va, riporta il messaggio mostrato a schermo (o la riga del log CSV): è il modo più rapido per correggere.

---

## 12. FAQ

**Posso cancellare gli originali dopo la compressione?**
Puoi farlo manualmente dopo aver controllato a occhio qualche file, oppure attivando l'opzione `[O] Elimina originali` in `[6] Impostazioni` (che elimina il sorgente solo se la conversione di quel singolo file termina con stato `OK`). Per i video da stabilizzare con Gyroflow tieni sempre gli originali.

**Quanto spazio risparmio?**
Dipende dalla sorgente e dalla scena. Sorgenti H.264 ad alto bitrate (Sony) arrivano facilmente al -75/-85%; sorgenti HEVC già efficienti (DJI) al -50/-70%.

**Perché la GPU e non la CPU?**
Su GPU Intel un clip passa da circa 2,4 fps (x265 `slow`) a oltre 100 fps. A parità di qualità percepita x265 può dare file leggermente più piccoli, ma impiega ore invece di minuti. Per un archivio da lasciare in elaborazione di notte, x265 resta un'opzione valida.

**Il file "sembra uguale", perché la qualità conta?**
Perché ricodificare accumula perdita: una compressione moderata è invisibile, ma più passaggi successivi no. Comprimi **dall'originale**, mai da un file già compresso.

**Posso comprimere due volte lo stesso file?**
Sconsigliato. Lo script salta le foto già a bassa qualità, ma per i video non c'è un controllo equivalente: parti sempre dagli originali.

**Funziona con altre fotocamere (GoPro, iPhone...)?**
Per i video probabilmente sì, se il contenitore è MP4/MOV; le tracce dati proprietarie vengono comunque escluse. Per le foto, qualunque JPEG. Non è stato testato su altri modelli.

**Come ripristino i valori di default?**
Elimina `squeeze.config.json` accanto allo script.

**Posso lanciarlo su una cartella di rete o su un disco esterno?**
Sì, ma la velocità dipende dal disco. Meglio lavorare su un SSD locale e spostare i risultati dopo.

---

## 13. Personalizzare lo script

| Cosa | Dove |
|---|---|
| Aggiungere estensioni video/foto/audio/file affiancati | `Extensions`, `PhotoExtensions`, `OpusExtensions`, `SidecarExts` in `squeeze.config.json` |
| Cambiare i nomi/estensioni cercati per la copertina audio | `OpusCoverNames`, `OpusCoverExts` in `squeeze.config.json` |
| Cambiare il separatore degli artisti | Ramo `ARTIST` in `Get-OpusComments` (PowerShell) / `get_opus_comments` (Python) |
| Cambiare i parametri dell'encoder QSV | Funzione `Invoke-Encode`, variabile `$venc` nel ramo `qsv` |
| Cambiare l'incremento dei retry | Variabili `$qStep` / `$qMin` in `Invoke-VideoJob`, `$newQ = $q + 3` in `Invoke-PhotoJob` |
| Usare un altro formato audio | Variabile `$audio` in `Invoke-Encode` |
| Aggiungere un preset | Blocco `'P'` in `Show-SettingsMenu` |
| Più o meno precisione del confronto metadati | `Get-ExifToolKeys` (gruppi esclusi nella regex) |

Se modifichi lo script, salvalo come UTF-8 con BOM e ricontrolla la sintassi con:

```powershell
$e = $null; $t = $null
[void][System.Management.Automation.Language.Parser]::ParseFile("squeeze.ps1", [ref]$t, [ref]$e)
if ($e) { $e | ForEach-Object { $_.Message } } else { "PARSE OK" }
```

---

## 14. Glossario

| Termine | Significato |
|---|---|
| **HEVC / H.265** | Codec video moderno, circa il doppio di efficienza rispetto a H.264 |
| **AVC / H.264** | Codec video diffuso (usato dalla Sony nel tuo caso) |
| **NVENC** | Encoder video hardware su GPU NVIDIA (GeForce RTX / Quadro) |
| **QSV (Quick Sync Video)** | Encoder/decoder hardware nelle GPU Intel |
| **x265** | Encoder HEVC software (CPU): lento ma molto efficiente |
| **CQ** | *Constant Quality*: parametro di qualità costante per NVENC (più basso = migliore qualità) |
| **CRF** | *Constant Rate Factor*: qualità costante di x265 (più basso = migliore) |
| **global_quality** | Equivalente del CRF per QSV (modalità ICQ) |
| **Bitrate** | Dati al secondo di video (Mbps); più alto = file più grande |
| **VMAF** | Metrica di qualità video (0-100) sviluppata da Netflix; ~95+ = differenza impercettibile |
| **SSIM** | Metrica di somiglianza tra immagini (0-1); 1 = identiche |
| **Sottocampionamento croma (4:2:0 / 4:2:2 / 4:4:4)** | Quanta risoluzione ha il colore rispetto alla luminosità |
| **10 bit / 8 bit** | Profondità di colore; il 10 bit ha gradazioni più morbide |
| **Metadati** | Dati accessori: data, modello, ISO, obiettivo, GPS, ecc. |
| **EXIF / XMP / IPTC / ICC** | Tipi di metadati/profili incorporati nelle foto |
| **MakerNote** | Area EXIF proprietaria del produttore (Sony, Canon...) |
| **MPF** | *Multi-Picture Format*: seconda immagine incorporata nel JPEG (anteprima) |
| **Traccia dati (`djmd`, `dbgi`, `rtmd`)** | Telemetria proprietaria DJI/Sony dentro il file video |
| **Timecode** | Codice orario del fotogramma |
| **Progressive JPEG** | JPEG che si carica per gradi di nitidezza; di solito un po' più piccolo |
| **Opus** | Codec audio con perdita moderno ed efficiente; qui dentro un contenitore Ogg |
| **Ogg** | Contenitore che ospita i file Opus; i tag sono **commenti Vorbis** |
| **Commento Vorbis** | Tag nel formato `CHIAVE=valore`; la stessa chiave può ripetersi (è ciò che permette gli artisti multipli) |
| **FLAC** | Codec audio **lossless** (senza perdita) |
| **WAV** | Audio PCM non compresso; metadati nei chunk `RIFF`/`INFO` |
| **VBR** | *Variable Bit Rate*: il bitrate varia con la complessità dell'audio |
| **Copertina** | Immagine dell'album; qui salvata come file (`cover.jpg`/...) nella cartella `opus`, non incorporata |
| **Sidecar** | File accessorio affiancato al media (XML, SRT, XMP) |
| **`.part`** | File temporaneo in scrittura, rinominato a fine lavoro |

---

## 15. Licenza

Questo software è distribuito con licenza open source **MIT**. Consulta il file [LICENSE](LICENSE) per il testo completo e le condizioni legali.
