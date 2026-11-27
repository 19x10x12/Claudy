# ScratchBrowser

A web browser written completely from scratch in Python. No WebKit, Gecko or Blink: the networking layer, HTML parser, CSS engine, layout engine and renderer are all hand-written.

> **Status:** experimental learning project. It is not a replacement for a real browser.

## What's inside

| Component | What it does |
|---|---|
| **Networking** | HTTP/1.1 and HTTPS over raw sockets, redirects, chunked transfer, gzip/deflate |
| **HTML** | Own tokenizer and DOM builder, tolerant of broken markup, entities |
| **CSS** | Own parser, selectors, specificity, cascade, inheritance, `@media`, shorthands |
| **Layout** | Blocks, inline text with line breaking, margins, padding, borders, lists, tables |
| **Rendering** | A display list drawn on a Tk canvas |
| **UI** | Address bar, back/forward/reload, clickable links, anchors, scrolling |

## Install and run

You only need Python 3.8+ with Tkinter (included with most Python installs; on Debian/Ubuntu: `sudo apt install python3-tk`). No external packages are required.

```bash
python3 scratchbrowser.py                      # start page
python3 scratchbrowser.py https://example.com  # open a URL
python3 scratchbrowser.py page.html            # open a local file
```

## Shortcuts

| Key | Action |
|---|---|
| `Ctrl+L` | Focus the address bar |
| `Ctrl+R` | Reload |
| `Alt+←` / `Alt+→` | Back / forward |
| `↑ ↓ PgUp PgDn Home End` | Scroll |

Text that is not a URL is sent to DuckDuckGo as a search query.

## What works

- Static sites such as `info.cern.ch`, `example.com`, documentation and text pages
- Headings, paragraphs, lists (nested and numbered), tables, `<pre>`, links
- Bold, italic, underline and strikethrough
- Colors, backgrounds, margins, padding, borders, `max-width`, `margin: auto`
- PNG and GIF images (including `data:` URLs)
- External stylesheets and `<style>` blocks

## Limitations

- **No JavaScript.** Sites that depend on it (Google, YouTube, Instagram, etc.) show little or nothing.
- **No floats, flexbox, grid or `position`.** Flex and grid are rendered as plain blocks, so modern layouts end up stacked vertically.
- **No JPEG, WebP or SVG.** These show a box with the alt text.
- **No `var()` or `calc()`.** Those CSS declarations are skipped.
- Forms are drawn but cannot be submitted.
- No cookies, caching or tabs.

## Code structure

Everything lives in one file, `scratchbrowser.py`, in five parts:

1. `fetch()`: networking
2. `parse_html()`: HTML to DOM
3. `parse_css()`, `compute_style()`: CSS and cascade
4. `Layout`: layout engine, produces a display list
5. `Browser`: window, navigation and painting

Tkinter is used only as a drawing surface (window, canvas, fonts); no rendering logic comes from it. From the Python standard library only `socket`, `ssl` and `zlib` are used for the networking.

## Roadmap

- [ ] Floats and flexbox
- [ ] More image formats
- [ ] Cookies and form submission
- [ ] Tabs
- [ ] A JavaScript interpreter (big project)

## Known caveat

The HTML, CSS and layout layers were tested with a mock font. The networking layer and the window have had limited testing. If you find a bug, please open an issue and include the error message and the URL.

## License

Pick a license (for example MIT) and add a `LICENSE` file.
