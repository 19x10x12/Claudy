# ScratchBrowser

Een webbrowser, helemaal from scratch geschreven in Python. Geen WebKit, Gecko of Blink: de netwerklaag, HTML-parser, CSS-engine, layout-engine en renderer zijn allemaal zelf gemaakt.

> **Status:** experimenteel leerproject. Het is geen vervanger voor een echte browser.

## Wat zit erin

| Onderdeel | Wat het doet |
|---|---|
| **Netwerk** | HTTP/1.1 en HTTPS op ruwe sockets, redirects, chunked transfer, gzip/deflate |
| **HTML** | Eigen tokenizer en DOM-bouwer, tolerant voor kapotte HTML, entities |
| **CSS** | Eigen parser, selectors, specificiteit, cascade, overerving, `@media`, shorthands |
| **Layout** | Blokken, inline-tekst met regelafbreking, marges, padding, randen, lijsten, tabellen |
| **Rendering** | Een display list die op een Tk-canvas wordt getekend |
| **UI** | Adresbalk, terug/vooruit/herladen, klikbare links, ankers, scrollen |

## Installeren en starten

Je hebt alleen Python 3.8+ nodig, met Tkinter (zit bij de meeste Python-installaties; op Debian/Ubuntu: `sudo apt install python3-tk`). Er zijn geen externe packages nodig.

```bash
python3 scratchbrowser.py                      # startpagina
python3 scratchbrowser.py https://example.com  # open een URL
python3 scratchbrowser.py pagina.html          # open een lokaal bestand
```

## Sneltoetsen

| Toets | Actie |
|---|---|
| `Ctrl+L` | Adresbalk selecteren |
| `Ctrl+R` | Herladen |
| `Alt+←` / `Alt+→` | Terug / vooruit |
| `↑ ↓ PgUp PgDn Home End` | Scrollen |

Tekst die geen URL is, wordt als zoekopdracht naar DuckDuckGo gestuurd.

## Wat werkt

- Statische sites zoals `info.cern.ch`, `example.com`, documentatie en tekstpagina's
- Koppen, alinea's, lijsten (genest en genummerd), tabellen, `<pre>`, links
- Vet, cursief, onderstreept en doorgestreept
- Kleuren, achtergronden, marges, padding, randen, `max-width`, `margin: auto`
- PNG- en GIF-afbeeldingen (ook `data:`-URL's)
- Externe stylesheets en `<style>`-blokken

## Beperkingen

- **Geen JavaScript.** Sites die daarvan afhangen (Google, YouTube, Instagram, enzovoort) tonen weinig of niets.
- **Geen floats, flexbox, grid of `position`.** Flex en grid worden als gewone blokken getoond, dus moderne layouts staan onder elkaar.
- **Geen JPEG, WebP of SVG.** Die tonen een vakje met de alt-tekst.
- **Geen `var()` of `calc()`.** Die CSS-declaraties worden overgeslagen.
- Formulieren worden alleen getekend en niet verstuurd.
- Geen cookies, caching of tabbladen.

## Opbouw van de code

Alles staat in één bestand, `scratchbrowser.py`, in vijf delen:

1. `fetch()`: netwerk
2. `parse_html()`: HTML naar DOM
3. `parse_css()`, `compute_style()`: CSS en cascade
4. `Layout`: layout-engine, geeft een display list
5. `Browser`: venster, navigatie en tekenen

Tkinter wordt alleen gebruikt als tekenvlak (venster, canvas, lettertypes). De rendering-logica zit er niet in. Uit de Python-standaardbibliotheek komen alleen `socket`, `ssl` en `zlib`.

## Roadmap

- [ ] Floats en flexbox
- [ ] Meer afbeeldingsformaten
- [ ] Cookies en formulieren versturen
- [ ] Tabbladen
- [ ] Een JavaScript-interpreter (groot project)

## Bekende kanttekening

De HTML-, CSS- en layoutlaag is getest met een nep-lettertype. De netwerklaag en het venster zijn nog beperkt getest. Vond je een bug? Open een issue en voeg de foutmelding en de URL toe.

## Licentie

Kies zelf een licentie (bijvoorbeeld MIT) en voeg een `LICENSE`-bestand toe.
