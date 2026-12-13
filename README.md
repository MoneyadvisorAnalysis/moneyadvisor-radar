# moneyadvisor-radar

Ogni mattina legge gli ultimi post delle pagine Instagram elencate in `pages.csv`, tramite l'API ufficiale di Meta (Business Discovery), e salva i risultati in `data/`. Il menu di idee delle 7:45 parte da `data/report.md`.

## Cosa c'è

- `pages.csv`: le pagine monitorate, con il ruolo di ciascuna e cosa l'agente può prenderne. Per aggiungere o togliere una pagina basta modificare questo file. Funziona solo con account professionali (Business o Creator).
- `radar.py`: lo script. Usa solo Python standard.
- `.github/workflows/radar.yml`: la programmazione (ogni giorno alle 03:00 UTC, cioè le 4:00 in inverno e le 5:00 in estate: GitHub a volte parte con ore di ritardo).
- `data/report.md`: la sintesi del giorno. `data/posts.csv`: lo storico di tutti i post visti. `data/snapshots/`: i dati grezzi giorno per giorno.

## Blog

`blogs.py` controlla ogni notte i siti di `blogs.csv` (SCF, consulenti, divulgatori) e scrive in `data/blogs.md` solo gli articoli nuovi. Per aggiungere un sito basta una riga in `blogs.csv` con l'indirizzo della pagina del blog. I siti che non rispondono finiscono in fondo al report, sotto "Siti non letti".

## Configurazione (una volta sola)

In GitHub, nel repository: **Settings › Secrets and variables › Actions**.

- Scheda **Secrets** › New repository secret: nome `INSTAGRAM_TOKEN`, valore il token di Meta a lunga durata.
- Scheda **Variables** › New repository variable: nome `IG_USER_ID`, valore `17841447571726724`.

Per provarlo subito: scheda **Actions** › Radar Instagram › **Run workflow**.

## Quando il token scade

Il token di Meta dura 60 giorni. Quando scade, `data/report.md` mostra un avviso e GitHub manda un'email di errore. Per rinnovarlo: Graph API Explorer › Generate Access Token (app moneyadvisor radar, stessi 6 permessi) › Debugger del token › Extend Access Token, poi aggiorna il segreto `INSTAGRAM_TOKEN`.

Il token non va mai scritto in un file di questo repository.

## Immagini per Instagram

`tools/render_artboards.py` trasforma le tavole di un carosello (file `.dc.html` del canvas Design) in JPEG pronti da caricare: slide 1080×1350 e storie 1080×1920. In `assets/` ci sono i loghi, chiamati con l'id con cui sono caricati nei canvas. I font si scaricano con `npm install @fontsource/montserrat @fontsource/inter`.
