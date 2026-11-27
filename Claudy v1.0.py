#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ScratchBrowser - een webbrowser helemaal from scratch.

Zelf geschreven (geen WebKit/Gecko/Blink, geen html.parser, geen requests):
  1. HTTP/1.1 + TLS-socket client (redirects, chunked, gzip/deflate)
  2. HTML-tokenizer + DOM-boom bouwer
  3. CSS-parser, selectors, specificiteit, cascade, overerving
  4. Layout-engine (block, inline, regelafbreking, tabellen, marges, lijsten)
  5. Renderer (tekent een display list op een Tk-canvas)

Tkinter wordt ALLEEN gebruikt als "pixels op een scherm" (venster, canvas, lettertypes).

Gebruik:  python3 scratchbrowser.py [url | bestand.html]
"""
import socket, ssl, zlib, re, sys, os, queue, threading, base64, mimetypes, colorsys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit, urljoin, unquote, quote
import tkinter as tk
import tkinter.font as tkfont

sys.setrecursionlimit(20000)
VP = [1000, 700]  # viewport (breedte, hoogte)

# ======================================================================
# 1. NETWERK
# ======================================================================
HOME = """<html><head><title>ScratchBrowser</title>
<style>
 body{font-family:sans-serif;margin:0;background:#f4f6fb;color:#222}
 .hero{background:#2b4c9b;color:white;padding:30px 40px}
 .hero h1{margin:0;font-size:36px}
 .wrap{max-width:760px;margin:0 auto;padding:20px 40px}
 .card{background:white;border:1px solid #ccd;padding:12px 18px;margin:14px 0}
 code{background:#eee;padding:0 3px}
 a{color:#1a56db}
 .ok{color:green} .no{color:#b00}
 td,th{border:1px solid #bbb;padding:4px 10px}
 th{background:#dde5f7}
</style></head><body>
<div class="hero"><h1>ScratchBrowser</h1><p>Een webbrowser gebouwd van niets af.</p></div>
<div class="wrap">
<div class="card"><h2>Probeer het</h2>
<p>Typ een URL in de balk, bijvoorbeeld <a href="http://example.com">example.com</a>,
<a href="http://info.cern.ch">info.cern.ch</a> (de eerste website ooit) of
<a href="https://nl.wikipedia.org/wiki/Webbrowser">Wikipedia</a>.</p></div>
<div class="card"><h2>Wat werkt</h2>
<ul><li>HTTP en HTTPS, redirects, gzip</li><li><b>Vet</b>, <i>cursief</i>, <u>onderstreept</u>, <s>doorgestreept</s></li>
<li>CSS: selectors, specificiteit, overerving, marges, padding, randen, achtergronden</li>
<li>Lijsten:<ol><li>genummerd</li><li>en genest</li></ol></li>
<li>Tabellen, afbeeldingen (PNG/GIF), klikbare links, terug/vooruit</li></ul></div>
<div class="card"><h2>Tabel</h2>
<table><tr><th>Onderdeel</th><th>Status</th></tr>
<tr><td>HTML-parser</td><td class="ok">werkt</td></tr>
<tr><td>CSS</td><td class="ok">grotendeels</td></tr>
<tr><td>JavaScript</td><td class="no">nog niet</td></tr></table></div>
<blockquote>Sneltoetsen: Ctrl+L adresbalk, Ctrl+R herladen, Alt+links/rechts navigeren.</blockquote>
<pre>pre-tekst
   blijft  staan
      zoals het is</pre>
</div></body></html>"""


def dechunk(b):
    out = bytearray()
    while b:
        i = b.find(b"\r\n")
        if i < 0:
            break
        try:
            n = int(b[:i].split(b";")[0].strip() or b"0", 16)
        except ValueError:
            break
        if n == 0:
            break
        out += b[i + 2:i + 2 + n]
        b = b[i + 2 + n + 2:]
    return bytes(out)


def fetch(url, depth=0, max_bytes=30_000_000):
    """Haal een URL op. Geeft (eind_url, headers(lowercase), body_bytes)."""
    if depth > 10:
        raise IOError("Te veel redirects")
    p = urlsplit(url)
    if p.scheme == "about":
        return url, {"content-type": "text/html"}, HOME.encode("utf-8")
    if p.scheme == "file":
        path = unquote(p.path)
        if re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
        with open(path, "rb") as f:
            data = f.read()
        ctype = mimetypes.guess_type(path)[0] or "text/plain"
        return url, {"content-type": ctype}, data
    if p.scheme not in ("http", "https"):
        raise IOError("Protocol niet ondersteund: " + p.scheme)
    host = p.hostname
    https = p.scheme == "https"
    port = p.port or (443 if https else 80)
    sock = socket.create_connection((host, port), timeout=15)
    if https:
        sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
    path = (p.path or "/") + ("?" + p.query if p.query else "")
    hosthdr = host if port in (80, 443) else "%s:%d" % (host, port)
    req = ("GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: ScratchBrowser/1.0\r\n"
           "Accept: text/html,text/css,image/png,image/gif,*/*;q=0.5\r\n"
           "Accept-Encoding: gzip, deflate\r\nAccept-Language: nl,en;q=0.8\r\n"
           "Connection: close\r\n\r\n") % (path, hosthdr)
    sock.sendall(req.encode("latin-1"))
    buf = bytearray()
    try:
        while len(buf) < max_bytes:
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk
    except (ssl.SSLError, socket.timeout, ConnectionResetError):
        if not buf:
            raise
    finally:
        sock.close()
    head, _, body = bytes(buf).partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    headers = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    if "chunked" in headers.get("transfer-encoding", "").lower():
        body = dechunk(body)
    enc = headers.get("content-encoding", "").lower()
    try:
        if enc == "gzip":
            body = zlib.decompress(body, 16 + zlib.MAX_WBITS)
        elif enc == "deflate":
            try:
                body = zlib.decompress(body)
            except zlib.error:
                body = zlib.decompress(body, -zlib.MAX_WBITS)
    except zlib.error:
        pass
    if status in (301, 302, 303, 307, 308) and "location" in headers:
        return fetch(urljoin(url, headers["location"]), depth + 1)
    return url, headers, body


def decode_text(headers, body):
    enc = None
    m = re.search(r"charset=([\w-]+)", headers.get("content-type", ""), re.I)
    if m:
        enc = m.group(1)
    else:
        m = re.search(rb"charset=[\"']?([\w-]+)", body[:3000], re.I)
        if m:
            enc = m.group(1).decode("ascii", "ignore")
    try:
        return body.decode(enc or "utf-8", "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


# ======================================================================
# 2. HTML -> DOM
# ======================================================================
ENT = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'", "nbsp": "\u00a0",
       "copy": "©", "reg": "®", "trade": "™", "hellip": "…", "mdash": "—", "ndash": "–",
       "laquo": "«", "raquo": "»", "euro": "€", "times": "×", "middot": "·", "bull": "•",
       "lsquo": "‘", "rsquo": "’", "ldquo": "“", "rdquo": "”", "eacute": "é", "egrave": "è",
       "euml": "ë", "iuml": "ï", "ouml": "ö", "uuml": "ü", "auml": "ä", "deg": "°",
       "pound": "£", "yen": "¥", "cent": "¢", "sect": "§", "para": "¶", "larr": "←",
       "rarr": "→", "uarr": "↑", "darr": "↓", "check": "✓", "hearts": "♥"}


def decode_entities(s):
    if "&" not in s:
        return s

    def rep(m):
        e = m.group(1)
        if e[0] == "#":
            try:
                return chr(int(e[2:], 16) if e[1] in "xX" else int(e[1:]))
            except (ValueError, OverflowError):
                return m.group(0)
        return ENT.get(e, m.group(0))
    return re.sub(r"&(#[xX]?[0-9a-fA-F]+|\w+);", rep, s)


class Node:
    def __init__(self, tag=None, attrs=None, parent=None, text=None):
        self.tag, self.attrs, self.parent, self.text = tag, attrs or {}, parent, text
        self.children = []
        self.cs = None
        self.hb = None
        self.imgdata = None
        self.photo0 = False


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "source", "track", "wbr", "param"}
RAW = {"script", "style", "textarea", "title"}
CLOSES_P = {"p", "div", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "pre",
            "blockquote", "hr", "form", "section", "article", "header", "footer", "nav",
            "aside", "main", "dl", "dd", "dt", "fieldset", "address", "figure", "center"}
TOKRE = re.compile(r"<!--.*?-->|<![^>]*>|<\?[^>]*>|</?[a-zA-Z][^>]*>|[^<]+|<", re.S)
ATTRE = re.compile(r"""([^\s=/>"']+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?""")


def parse_html(src):
    root = Node("html")
    stack = [root]

    def close_until(names, stops):
        for i in range(len(stack) - 1, 0, -1):
            if stack[i].tag in names:
                del stack[i:]
                return
            if stack[i].tag in stops:
                return

    pos, n = 0, len(src)
    while pos < n:
        m = TOKRE.match(src, pos)
        if not m:
            break
        t = m.group()
        pos = m.end()
        if t.startswith("<!") or t.startswith("<?"):
            continue
        if t.startswith("</"):
            name = t[2:-1].strip().split()
            name = name[0].lower() if name else ""
            for i in range(len(stack) - 1, 0, -1):
                if stack[i].tag == name:
                    del stack[i:]
                    break
        elif t.startswith("<") and len(t) > 1:
            body = t[1:-1]
            selfclose = body.endswith("/")
            mm = re.match(r"[^\s/>]+", body)
            name = mm.group().lower()
            attrs = {}
            for am in ATTRE.finditer(body[mm.end():]):
                v = am.group(2) if am.group(2) is not None else (
                    am.group(3) if am.group(3) is not None else (am.group(4) or ""))
                attrs.setdefault(am.group(1).lower(), decode_entities(v))
            if name == "html":
                root.attrs.update(attrs)
                continue
            if name in CLOSES_P:
                close_until({"p"}, {"div", "td", "th", "li", "table", "body", "blockquote", "section"})
            if name == "li":
                close_until({"li"}, {"ul", "ol"})
            elif name in ("dt", "dd"):
                close_until({"dt", "dd"}, {"dl"})
            elif name in ("td", "th"):
                close_until({"td", "th"}, {"tr", "table"})
            elif name == "tr":
                close_until({"tr"}, {"table"})
            elif name in ("tbody", "thead", "tfoot"):
                close_until({"tbody", "thead", "tfoot"}, {"table"})
            elif name == "option":
                close_until({"option"}, {"select"})
            node = Node(name, attrs, stack[-1])
            stack[-1].children.append(node)
            if name in VOID or selfclose:
                continue
            if name in RAW:
                idx = src.lower().find("</" + name, pos)
                if idx < 0:
                    idx = n
                raw = src[pos:idx]
                if raw:
                    if name in ("title", "textarea"):
                        raw = decode_entities(raw)
                    node.children.append(Node(None, parent=node, text=raw))
                gt = src.find(">", idx)
                pos = gt + 1 if gt >= 0 else n
                continue
            stack.append(node)
        else:
            par = stack[-1]
            if par.tag in ("pre", "textarea") and not par.children and t.startswith("\n"):
                t = t[1:]
            if t:
                par.children.append(Node(None, parent=par, text=decode_entities(t)))
    return root


def walk(node):
    yield node
    for c in node.children:
        yield from walk(c)


def text_of(node):
    return "".join(n.text for n in walk(node) if n.tag is None and n.text)


# ======================================================================
# 3. CSS
# ======================================================================
SIDES = ("top", "right", "bottom", "left")
BSTYLES = {"none", "hidden", "solid", "dashed", "dotted", "double", "groove", "ridge", "inset", "outset"}
NAMED = {"black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000",
         "blue": "#0000ff", "yellow": "#ffff00", "gray": "#808080", "grey": "#808080",
         "orange": "#ffa500", "purple": "#800080", "silver": "#c0c0c0", "navy": "#000080",
         "teal": "#008080", "maroon": "#800000", "lime": "#00ff00", "aqua": "#00ffff",
         "cyan": "#00ffff", "fuchsia": "#ff00ff", "magenta": "#ff00ff", "pink": "#ffc0cb",
         "brown": "#a52a2a", "gold": "#ffd700", "lightgray": "#d3d3d3", "lightgrey": "#d3d3d3",
         "darkgray": "#a9a9a9", "darkgrey": "#a9a9a9", "lightblue": "#add8e6",
         "darkblue": "#00008b", "darkred": "#8b0000", "darkgreen": "#006400", "crimson": "#dc143c",
         "coral": "#ff7f50", "indigo": "#4b0082", "violet": "#ee82ee", "whitesmoke": "#f5f5f5",
         "beige": "#f5f5dc", "tomato": "#ff6347", "skyblue": "#87ceeb", "steelblue": "#4682b4",
         "royalblue": "#4169e1", "dodgerblue": "#1e90ff", "slategray": "#708090",
         "rebeccapurple": "#663399", "orangered": "#ff4500", "khaki": "#f0e68c",
         "lightgreen": "#90ee90", "lightyellow": "#ffffe0", "salmon": "#fa8072",
         "turquoise": "#40e0d0", "gainsboro": "#dcdcdc", "ivory": "#fffff0", "tan": "#d2b48c"}


def parse_color(v):
    v = (v or "").strip().lower()
    if v in NAMED:
        return NAMED[v]
    m = re.match(r"^#([0-9a-f]{3,8})$", v)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            return "#" + "".join(c * 2 for c in h[:3])
        if len(h) in (6, 8):
            return "#" + h[:6]
        return None
    m = re.match(r"^(rgb|hsl)a?\(([^)]*)\)$", v)
    if m:
        parts = [p for p in re.split(r"[\s,/]+", m.group(2).strip()) if p]
        try:
            if len(parts) >= 4:
                a = parts[3]
                a = float(a[:-1]) / 100 if a.endswith("%") else float(a)
                if a < 0.5:
                    return None
            if m.group(1) == "rgb":
                rgb = [float(x[:-1]) * 2.55 if x.endswith("%") else float(x) for x in parts[:3]]
            else:
                h = float(parts[0].replace("deg", "")) / 360 % 1
                s = float(parts[1].rstrip("%")) / 100
                l = float(parts[2].rstrip("%")) / 100
                rgb = [c * 255 for c in colorsys.hls_to_rgb(h, l, s)]
            return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c)))) for c in rgb)
        except (ValueError, IndexError):
            return None
    return None


def plen(v, fs=16.0):
    """CSS-lengte -> float (px), 'auto' of 'NN%' (string)."""
    v = v.strip().lower()
    if v in ("auto", ""):
        return "auto"
    m = re.match(r"^(-?[\d.]+)(px|em|rem|pt|%|ex|ch|vw|vh|cm|mm|in)?$", v)
    if not m:
        return 0.0
    try:
        n = float(m.group(1))
    except ValueError:
        return 0.0
    u = m.group(2)
    if u == "%":
        return "%g%%" % n
    f = {None: 1, "px": 1, "em": fs, "rem": 16, "pt": 4 / 3, "ex": fs / 2, "ch": fs / 2,
         "vw": VP[0] / 100, "vh": VP[1] / 100, "cm": 37.8, "mm": 3.78, "in": 96}[u]
    return n * f


def opt_len(d, k, fs):
    v = d.get(k)
    if v is None or v.strip().lower() in ("none", "auto", "initial", "inherit", "unset", ""):
        return None
    r = plen(v, fs)
    return None if r == "auto" else r


def expand(p, v):
    if p in ("margin", "padding"):
        vs = v.split()
        if not 1 <= len(vs) <= 4:
            return []
        idx = {1: (0, 0, 0, 0), 2: (0, 1, 0, 1), 3: (0, 1, 2, 1), 4: (0, 1, 2, 3)}[len(vs)]
        return [("%s-%s" % (p, SIDES[i]), vs[idx[i]]) for i in range(4)]
    if p in ("border-width", "border-color", "border-style"):
        vs = re.findall(r"rgba?\([^)]*\)|\S+", v)
        if not 1 <= len(vs) <= 4:
            return []
        idx = {1: (0, 0, 0, 0), 2: (0, 1, 0, 1), 3: (0, 1, 2, 1), 4: (0, 1, 2, 3)}[len(vs)]
        kind = p.split("-")[1]
        return [("border-%s-%s" % (SIDES[i], kind), vs[idx[i]]) for i in range(4)]
    if p == "border" or (p.startswith("border-") and p[7:] in SIDES):
        sides = SIDES if p == "border" else [p[7:]]
        w = st = col = None
        for t in re.findall(r"rgba?\([^)]*\)|hsla?\([^)]*\)|\S+", v):
            if t in BSTYLES:
                st = t
            elif re.match(r"^[\d.]+(px|em|pt)?$|^(thin|medium|thick)$", t):
                w = t
            else:
                col = t
        out = []
        for s in sides:
            out += [("border-%s-width" % s, w or "medium"), ("border-%s-style" % s, st or "none"),
                    ("border-%s-color" % s, col or "currentcolor")]
        return out
    if p == "background":
        for t in re.findall(r"rgba?\([^)]*\)|hsla?\([^)]*\)|\S+", v):
            if parse_color(t):
                return [("background-color", t)]
        return [("background-color", "transparent")]
    if p == "list-style":
        return [("list-style-type", "none" if "none" in v else v.split()[0])]
    if p == "font":
        out = []
        for t in v.split():
            if re.match(r"^[\d.]+(px|pt|em|rem|%)(/[\d.a-z%]+)?$", t):
                out.append(("font-size", t.split("/")[0]))
            elif t in ("bold", "bolder") or (t.isdigit() and len(t) == 3):
                out.append(("font-weight", t))
            elif t in ("italic", "oblique"):
                out.append(("font-style", t))
        out.append(("font-family", v))
        return out
    return [(p, v)]


def parse_decls(text):
    out = []
    for part in re.split(r";(?![^(]*\))", text):
        if ":" not in part:
            continue
        p, v = part.split(":", 1)
        p, v = p.strip().lower(), v.strip()
        imp = bool(re.search(r"!\s*important\s*$", v, re.I))
        if imp:
            v = re.sub(r"!\s*important\s*$", "", v, flags=re.I).strip()
        if "var(" in v or "calc(" in v or not p or not v:
            continue
        for pp, vv in expand(p, v):
            out.append((pp, vv, imp))
    return out


def parse_compound(t):
    c = {"tag": None, "id": None, "cls": [], "attr": [], "first": False}
    pos = 0
    for m in re.finditer(r"(^[\w-]+|\*)|#([\w-]+)|\.([\w-]+)|\[([^\]]+)\]|:([\w-]+)", t):
        if m.start() != pos:
            return None
        pos = m.end()
        if m.group(1):
            c["tag"] = m.group(1).lower()
        elif m.group(2):
            c["id"] = m.group(2)
        elif m.group(3):
            c["cls"].append(m.group(3))
        elif m.group(4):
            am = re.match(r"\s*([\w-]+)\s*(?:([~|^$*]?=)\s*[\"']?([^\"']*)[\"']?)?\s*$", m.group(4))
            if not am:
                return None
            c["attr"].append((am.group(1).lower(), am.group(2), am.group(3)))
        else:
            ps = m.group(5)
            if ps == "first-child":
                c["first"] = True
            elif ps == "root":
                c["tag"] = "html"
            else:
                return None  # :hover, :nth-child(...) etc. -> niet ondersteund
    return c if pos == len(t) else None


def parse_selector(s):
    toks = re.findall(r"[>+~]|[^\s>+~]+", s.strip())
    comps, comb = [], " "
    for t in toks:
        if t in (">", "+", "~"):
            comb = t
            continue
        c = parse_compound(t)
        if c is None:
            return None
        comps.append((comb, c))
        comb = " "
    return comps or None


def specificity(sel):
    a = b = c = 0
    for _, k in sel:
        a += 1 if k["id"] else 0
        b += len(k["cls"]) + len(k["attr"]) + (1 if k["first"] else 0)
        c += 1 if k["tag"] and k["tag"] != "*" else 0
    return (a, b, c)


def media_ok(q):
    q = q.lower()
    if "print" in q and "screen" not in q and "all" not in q:
        return False
    if "prefers-color-scheme: dark" in q or "prefers-reduced-motion" in q:
        return False
    for kind, n in re.findall(r"(min|max)-width:\s*(\d+)px", q):
        if (kind == "min" and VP[0] < int(n)) or (kind == "max" and VP[0] > int(n)):
            return False
    return True


IMPORT_RE = re.compile(r"\s*@(?:import|charset|namespace)[^;]*;")


def parse_css(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    rules, i, n = [], 0, len(text)
    while i < n:
        m = IMPORT_RE.match(text, i)
        if m:
            i = m.end()
            continue
        j = text.find("{", i)
        if j < 0:
            break
        sel = text[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            depth += (text[k] == "{") - (text[k] == "}")
            k += 1
        body = text[j + 1:k - 1]
        i = k
        if sel.startswith("@"):
            if sel.startswith("@media") and media_ok(sel):
                rules += parse_css(body)
            continue
        decls = parse_decls(body)
        if not decls:
            continue
        for s in sel.split(","):
            ps = parse_selector(s)
            if ps:
                rules.append((ps, specificity(ps), decls))
    return rules


def match_compound(c, node):
    if node.tag is None:
        return False
    if c["tag"] and c["tag"] != "*" and c["tag"] != node.tag:
        return False
    if c["id"] and node.attrs.get("id") != c["id"]:
        return False
    if c["cls"]:
        have = node.attrs.get("class", "").split()
        if not all(x in have for x in c["cls"]):
            return False
    for name, op, val in c["attr"]:
        a = node.attrs.get(name)
        if a is None:
            return False
        if op is None:
            continue
        ok = ((op == "=" and a == val) or (op == "^=" and a.startswith(val)) or
              (op == "$=" and a.endswith(val)) or (op == "*=" and val in a) or
              (op == "~=" and val in a.split()) or (op == "|=" and (a == val or a.startswith(val + "-"))))
        if not ok:
            return False
    if c["first"]:
        sib = [x for x in node.parent.children if x.tag] if node.parent else []
        if not sib or sib[0] is not node:
            return False
    return True


def match_up(sel, i, node):
    if i == 0:
        return True
    comb, prev = sel[i][0], sel[i - 1][1]
    if comb == ">":
        p = node.parent
        return p is not None and match_compound(prev, p) and match_up(sel, i - 1, p)
    if comb == " ":
        p = node.parent
        while p is not None:
            if match_compound(prev, p) and match_up(sel, i - 1, p):
                return True
            p = p.parent
        return False
    sibs = [x for x in node.parent.children if x.tag] if node.parent else []
    k = sibs.index(node) if node in sibs else 0
    cand = sibs[k - 1:k] if (comb == "+" and k > 0) else (sibs[:k] if comb == "~" else [])
    return any(match_compound(prev, c) and match_up(sel, i - 1, c) for c in cand)


def match_sel(sel, node):
    return match_compound(sel[-1][1], node) and match_up(sel, len(sel) - 1, node)


UA_CSS = """
html{display:block}
head,script,style,title,meta,link,template,noscript,area,base,datalist,param,source,track{display:none}
body{display:block;margin:8px}
div,section,article,header,footer,nav,aside,main,form,fieldset,figure,figcaption,address,blockquote,
dl,dd,dt,pre,hr,p,ul,ol,h1,h2,h3,h4,h5,h6,center,details,summary,tr,td,th,tbody,thead,tfoot,caption,
legend,menu,dir{display:block}
table{display:table}
li{display:list-item}
p,dl,pre,figure{margin:16px 0}
ul,ol,menu,dir{margin:16px 0;padding-left:40px}
ul{list-style-type:disc} ol{list-style-type:decimal}
ul ul,ol ul{margin:0;list-style-type:circle} ol ol,ul ol{margin:0}
dd{margin-left:40px}
blockquote{margin:16px 40px}
h1{font-size:32px;font-weight:bold;margin:21px 0}
h2{font-size:24px;font-weight:bold;margin:20px 0}
h3{font-size:19px;font-weight:bold;margin:18px 0}
h4{font-size:16px;font-weight:bold;margin:21px 0}
h5{font-size:13px;font-weight:bold;margin:22px 0}
h6{font-size:11px;font-weight:bold;margin:24px 0}
b,strong,th{font-weight:bold} i,em,cite,var,dfn,address{font-style:italic}
a{color:#0000ee;text-decoration:underline}
u,ins{text-decoration:underline} s,del,strike{text-decoration:line-through}
pre,code,kbd,samp,tt{font-family:monospace} pre{white-space:pre}
hr{border-top:1px solid #888;margin:8px 0}
center{text-align:center}
th{text-align:center} td,th{padding:1px}
small{font-size:13px} big{font-size:19px} mark{background-color:yellow}
img{display:inline}
"""
_UA = None


def ua_rules():
    global _UA
    if _UA is None:
        _UA = parse_css(UA_CSS)
    return _UA


def build_rules(author_sheets):
    out, n = [], 0
    for origin, rules in [(0, ua_rules())] + [(1, r) for r in author_sheets]:
        for sel, spec, decls in rules:
            out.append((origin, spec, n, sel, decls))
            n += 1
    out.sort(key=lambda r: r[:3])
    return out


ROOT_CS = {"color": "#000000", "font-size": 16.0, "font-weight": False, "font-style": False,
           "text-align": "left", "white-space": "normal", "line-height": None,
           "text-decoration": "none", "mono": False, "serif": True, "href": None,
           "list-style-type": "disc"}
INH = tuple(ROOT_CS)
FONT_KW = {"xx-small": 9, "x-small": 10, "small": 13, "medium": 16, "large": 18,
           "x-large": 24, "xx-large": 32}


def presentational(node):
    a, t, d = node.attrs, node.tag, {}
    if "bgcolor" in a:
        d["background-color"] = a["bgcolor"]
    for k in ("width", "height"):
        if k in a and t in ("table", "td", "th", "img", "tr"):
            v = a[k].strip()
            if re.match(r"^\d+(\.\d+)?%$", v):
                d[k] = v
            elif re.match(r"^\d+(\.\d+)?(px)?$", v):
                d[k] = v.replace("px", "") + "px"
    if a.get("align") in ("left", "center", "right") and t in ("p", "div", "td", "th", "tr", "h1", "h2", "h3", "h4", "h5", "h6"):
        d["text-align"] = a["align"]
    if t == "table" and a.get("align") == "center":
        d["margin-left"] = d["margin-right"] = "auto"
    if t == "font" and "color" in a:
        d["color"] = a["color"]
    if t in ("td", "th"):
        p = node.parent
        while p is not None and p.tag != "table":
            p = p.parent
        if p is not None:
            b = p.attrs.get("border")
            if b and b != "0":
                for s in SIDES:
                    d["border-%s-width" % s], d["border-%s-style" % s], d["border-%s-color" % s] = "1px", "solid", "gray"
            cp = p.attrs.get("cellpadding")
            if cp and cp.isdigit():
                for s in SIDES:
                    d["padding-" + s] = cp + "px"
    return d


def cascade(node, rules):
    d = presentational(node)
    matched = [r for r in rules if match_sel(r[3], node)]
    inline = parse_decls(node.attrs["style"]) if "style" in node.attrs else []
    for imp in (False, True):
        for r in matched:
            for p, v, i in r[4]:
                if i == imp:
                    d[p] = v
        for p, v, i in inline:
            if i == imp:
                d[p] = v
    return d


def compute_style(node, parent, rules):
    d = cascade(node, rules)
    cs = {k: parent[k] for k in INH}
    pfs = parent["font-size"]
    v = d.get("font-size", "").strip().lower()
    if v and v != "inherit":
        if v in FONT_KW:
            fs = float(FONT_KW[v])
        elif v == "larger":
            fs = pfs * 1.2
        elif v == "smaller":
            fs = pfs / 1.2
        else:
            r = plen(v, pfs)
            fs = pfs * float(r[:-1]) / 100 if isinstance(r, str) and r != "auto" else (r if isinstance(r, float) else pfs)
        cs["font-size"] = fs = max(min(fs, 500.0), 1.0)
    fs = cs["font-size"]
    c = parse_color(d.get("color", ""))
    if c:
        cs["color"] = c
    if "font-weight" in d:
        w = d["font-weight"].lower()
        if w != "inherit":
            cs["font-weight"] = w in ("bold", "bolder") or (w.isdigit() and int(w) >= 600)
    if "font-style" in d and d["font-style"] != "inherit":
        cs["font-style"] = d["font-style"].lower() in ("italic", "oblique")
    if "font-family" in d:
        ff = d["font-family"].lower()
        cs["mono"] = any(k in ff for k in ("mono", "courier", "consolas"))
        cs["serif"] = (("serif" in ff and "sans" not in ff) or ff.lstrip("\"' ").startswith(("georgia", "times")))
    for k in ("text-align", "white-space"):
        if k in d and d[k] != "inherit":
            cs[k] = d[k].lower().strip()
    if "text-decoration" in d or "text-decoration-line" in d:
        cs["text-decoration"] = d.get("text-decoration", d.get("text-decoration-line", "")).lower()
    if "list-style-type" in d:
        cs["list-style-type"] = d["list-style-type"].lower()
    if "line-height" in d:
        lh = d["line-height"].strip().lower()
        if lh in ("normal", "inherit"):
            cs["line-height"] = None if lh == "normal" else cs["line-height"]
        elif re.match(r"^[\d.]+$", lh):
            cs["line-height"] = float(lh)
        else:
            r = plen(lh, fs)
            cs["line-height"] = (float(r[:-1]) / 100) if isinstance(r, str) and r != "auto" else (r / fs if isinstance(r, float) else None)
    if node.tag == "a":
        cs["href"] = node.attrs.get("href")
    disp = d.get("display", "inline").split()[0].lower()
    if disp in ("none", "list-item", "inline"):
        pass
    elif disp == "table" and node.tag == "table":
        pass
    elif disp in ("inline-block", "inline-flex", "inline-grid", "inline-table", "contents"):
        disp = "inline"
    else:
        disp = "block"
    if "hidden" in node.attrs:
        disp = "none"
    cs["display"] = disp
    cs["bg"] = parse_color(d.get("background-color", ""))
    for s in SIDES:
        cs["m-" + s] = plen(d.get("margin-" + s, "0"), fs)
        cs["p-" + s] = plen(d.get("padding-" + s, "0"), fs)
        st = d.get("border-%s-style" % s, "none").strip().lower()
        bw = d.get("border-%s-width" % s, "medium").strip().lower()
        bw = {"thin": 1.0, "medium": 3.0, "thick": 5.0}.get(bw) or plen(bw, fs)
        cs["b-" + s] = 0.0 if st in ("none", "hidden") or not isinstance(bw, float) else bw
        cs["bc-" + s] = parse_color(d.get("border-%s-color" % s, "")) or cs["color"]
    for k in ("width", "height", "max-width", "min-width", "min-height"):
        cs[k] = opt_len(d, k, fs)
    cs["border-box"] = d.get("box-sizing", "").strip() == "border-box"
    return cs


def style_tree(node, rules):
    for c in node.children:
        if c.tag is None:
            c.cs = node.cs
        else:
            c.cs = compute_style(c, node.cs, rules)
            if c.cs["display"] != "none":
                style_tree(c, rules)


# ======================================================================
# 4. LAYOUT
# ======================================================================
BLOCKISH = {"block", "list-item", "table"}
WS = " \t\n\r\f"
TOKRE2 = re.compile(r"[ \t\n\r\f]+|[^ \t\n\r\f]+")


def make_tkfont(family, px, bold, italic):
    return tkfont.Font(family=family, size=-px, weight="bold" if bold else "normal",
                       slant="italic" if italic else "roman")


class F:
    def __init__(self, f):
        self.f = f
        self.asc = f.metrics("ascent")
        self.desc = f.metrics("descent")
        self.cache = {}

    def measure(self, t):
        r = self.cache.get(t)
        if r is None:
            r = self.cache[t] = self.f.measure(t)
        return r


_FONTS = {}


def get_font(cs):
    size = max(int(round(cs["font-size"])), 1)
    key = (cs["mono"], cs["serif"], cs["font-weight"], cs["font-style"], size)
    f = _FONTS.get(key)
    if f is None:
        fam = "Courier" if cs["mono"] else ("Times" if cs["serif"] else "Helvetica")
        f = _FONTS[key] = F(make_tkfont(fam, size, cs["font-weight"], cs["font-style"]))
    return f


def has_block(n):
    if n.hb is None:
        n.hb = any(c.tag and c.cs["display"] != "none" and
                   (c.cs["display"] in BLOCKISH or has_block(c)) for c in n.children)
    return n.hb


class Layout:
    def __init__(self, width):
        self.W = width
        self.dl, self.links, self.anchors, self.photos = [], [], {}, []

    @staticmethod
    def L(v, base):
        if v is None or v == "auto":
            return None
        if isinstance(v, str):
            return base * float(v[:-1]) / 100
        return v

    # ---------- block layout ----------
    def block(self, node, x, y, w, pmb=0.0, fill=False, talign="left"):
        cs = node.cs
        L = self.L
        mt, mb = L(cs["m-top"], w) or 0, L(cs["m-bottom"], w) or 0
        ml, mr = L(cs["m-left"], w), L(cs["m-right"], w)
        pl, pr, pt, pb = [L(cs["p-" + k], w) or 0 for k in ("left", "right", "top", "bottom")]
        bl, br, bt, bb = cs["b-left"], cs["b-right"], cs["b-top"], cs["b-bottom"]
        extra = pl + pr + bl + br
        cw = None if fill else L(cs["width"], w)
        if cw is not None and cs["border-box"]:
            cw = max(0, cw - extra)
        auto_w = cw is None
        if cw is None:
            cw = w - (ml or 0) - (mr or 0) - extra
        mx = L(cs["max-width"], w)
        if mx is not None:
            cw = min(cw, mx - (extra if cs["border-box"] else 0))
        mn = L(cs["min-width"], w)
        if mn:
            cw = max(cw, mn - (extra if cs["border-box"] else 0))
        cw = max(cw, 0)
        tinfo = None
        if cs["display"] == "table":
            tinfo = self.table_prep(node, cw, auto_w and not fill)
            if tinfo and tinfo[1] is not None:
                cw = tinfo[1]
        total = cw + extra
        if ml is None and mr is None:
            ml = max((w - total) / 2, 0)
        elif ml is None:
            ml = max(w - total - mr, 0)
        elif mr is None and tinfo and auto_w:
            ml = ml + (max(w - total - ml, 0) / 2 if talign == "center" else (max(w - total - ml, 0) if talign == "right" else 0))
        ml = ml or 0
        top = y + (pmb + mt if min(pmb, mt) < 0 else max(pmb, mt))
        bx = x + ml
        cx, cy = bx + bl + pl, top + bt + pt
        idx = len(self.dl)
        self.dl.append(None)
        if "id" in node.attrs:
            self.anchors[node.attrs["id"]] = top
        lpmb = 0.0
        if tinfo is not None:
            end = self.table(node, cx, cy, tinfo[0])
        elif node.tag in ("img", "input", "button", "select", "textarea"):
            end = self.inline_run([node], cx, cy, cw, cs)
        elif node.tag == "hr":
            end = cy
        else:
            end, lpmb = self.flow(node, cx, cy, cw)
        if cs["display"] == "list-item":
            self.marker(node, cx, cy)
        hv = cs["height"]
        fixed_h = isinstance(hv, float)
        if not fixed_h and pb == 0 and bb == 0:
            mb_out = max(mb, lpmb) if min(mb, lpmb) >= 0 else mb + lpmb
            content_end = end
        else:
            mb_out = mb
            content_end = end + lpmb
        ch = content_end - cy
        if fixed_h:
            ch = hv - ((pt + pb + bt + bb) if cs["border-box"] else 0)
        mh = cs["min-height"]
        if isinstance(mh, float):
            ch = max(ch, mh - ((pt + pb + bt + bb) if cs["border-box"] else 0))
        bottom = cy + max(ch, 0) + pb + bb
        if cs["bg"]:
            self.dl[idx] = ("rect", bx, top, bx + total, bottom, cs["bg"])
        for side, th, rect in (("top", bt, (bx, top, bx + total, top + bt)),
                               ("bottom", bb, (bx, bottom - bb, bx + total, bottom)),
                               ("left", bl, (bx, top, bx + bl, bottom)),
                               ("right", br, (bx + total - br, top, bx + total, bottom))):
            if th:
                self.dl.append(("rect",) + rect + (cs["bc-" + side],))
        return bottom, mb_out

    def marker(self, node, cx, cy):
        cs = node.cs
        lt = cs["list-style-type"]
        if lt == "none":
            return
        f = get_font(cs)
        if lt == "decimal":
            n = 1 + sum(1 for s in node.parent.children[:node.parent.children.index(node)] if s.tag == "li")
            txt = "%d." % n
        else:
            txt = {"circle": "◦", "square": "▪"}.get(lt, "•")
        self.dl.append(("text", cx - f.measure(txt) - 8, cy, txt, f, cs["color"]))

    def flow(self, node, x, y, w):
        """Layout van de kinderen van node. Geeft (eind_y, laatste_marge_onder)."""
        cur, pmb, run = y, 0.0, []
        talign = node.cs["text-align"]

        def flush():
            nonlocal cur, pmb
            if run and any(n.tag is not None or n.text.strip(WS) for n in run):
                cur = self.inline_run(run, x, cur + pmb, w, node.cs)
                pmb = 0.0
            run.clear()
        for c in node.children:
            if c.tag is None:
                run.append(c)
                continue
            d = c.cs["display"]
            if d == "none":
                continue
            if d in BLOCKISH:
                flush()
                cur, pmb = self.block(c, x, cur, w, pmb, talign=talign)
            elif has_block(c):
                flush()
                cur, pmb = self.flow(c, x, cur + pmb, w)
            else:
                run.append(c)
        flush()
        return cur, pmb

    # ---------- tabellen ----------
    def pref(self, n):
        if n.tag is None:
            return get_font(n.cs).measure(" ".join(n.text.split()) + " ")
        if n.cs["display"] == "none":
            return 0
        parts = [self.pref(c) for c in n.children]
        pad = sum(self.L(n.cs[k], 0) or 0 for k in ("p-left", "p-right")) + n.cs["b-left"] + n.cs["b-right"]
        if n.tag == "img":
            return (n.cs["width"] if isinstance(n.cs["width"], float) else 40) + pad
        if any(c.tag and c.cs["display"] in BLOCKISH for c in n.children):
            return (max(parts) if parts else 0) + pad
        return sum(parts) + pad

    def table_prep(self, node, cw, shrink):
        rows = []

        def collect(n):
            for c in n.children:
                if c.tag == "tr":
                    rows.append(c)
                elif c.tag in ("tbody", "thead", "tfoot"):
                    collect(c)
        collect(node)
        grid = [[c for c in r.children if c.tag in ("td", "th") and c.cs["display"] != "none"] for r in rows]

        def span(c):
            try:
                return max(1, int(c.attrs.get("colspan", "1")))
            except ValueError:
                return 1
        ncols = max((sum(span(c) for c in g) for g in grid), default=0)
        if ncols == 0:
            return None
        widths = [None] * ncols
        pref = [20.0] * ncols
        for g in grid:
            col = 0
            for c in g:
                sp = span(c)
                if sp == 1 and col < ncols:
                    wv = self.L(c.cs["width"], cw)
                    if wv is not None and widths[col] is None:
                        widths[col] = wv + (0 if c.cs["border-box"] else 0)
                    pref[col] = max(pref[col], self.pref(c))
                col += sp
        known = sum(v for v in widths if v)
        unk = [i for i, v in enumerate(widths) if v is None]
        avail = max(cw - known, 0)
        if unk:
            tot = sum(pref[i] for i in unk)
            if shrink and tot <= avail:
                for i in unk:
                    widths[i] = pref[i]
            else:
                for i in unk:
                    widths[i] = pref[i] * avail / tot if tot else avail / len(unk)
        total = sum(widths)
        if total > cw and total:
            widths = [v * cw / total for v in widths]
            total = cw
        elif not shrink and unk == [] and total < cw and total:
            pass
        return ((rows, grid, widths, span), total if shrink else None)

    def table(self, node, x, y, info):
        rows, grid, widths, span = info
        for r, g in zip(rows, grid):
            top, maxb, px, col = y, y, x, 0
            placed = []
            for c in g:
                sp = span(c)
                cwid = sum(widths[col:col + sp])
                start = len(self.dl)
                bottom, _ = self.block(c, px, top, cwid, 0.0, fill=True)
                placed.append((start, len(self.dl), bottom, c.cs["b-bottom"]))
                maxb = max(maxb, bottom)
                px += cwid
                col += sp
            for start, end, bottom, bb in placed:  # cellen even hoog maken
                delta = maxb - bottom
                if delta < 0.5:
                    continue
                for i in range(start, end):
                    it = self.dl[i]
                    if it and it[0] == "rect" and abs(it[4] - bottom) < 0.01:
                        if bb and it[2] >= bottom - bb - 0.01:
                            self.dl[i] = ("rect", it[1], it[2] + delta, it[3], it[4] + delta, it[5])
                        else:
                            self.dl[i] = ("rect", it[1], it[2], it[3], it[4] + delta, it[5])
            y = maxb
        return y

    # ---------- inline layout ----------
    def word(self, text, cs, kind="word"):
        f = get_font(cs)
        lh = cs["line-height"] * cs["font-size"] if cs["line-height"] else f.asc + f.desc
        return {"t": kind, "text": text, "w": f.measure(text), "font": f, "cs": cs, "asc": f.asc,
                "desc": f.desc, "lh": lh, "nowrap": cs["white-space"] in ("pre", "nowrap")}

    def image(self, n):
        cs, a = n.cs, n.attrs
        ww = cs["width"] if isinstance(cs["width"], float) else None
        hh = cs["height"] if isinstance(cs["height"], float) else None
        photo = None
        if n.imgdata and n.photo0 is False:
            try:
                n.photo0 = tk.PhotoImage(data=base64.b64encode(n.imgdata))
            except Exception:
                n.photo0 = None
        if n.photo0:
            photo = n.photo0
            iw = photo.width()
            if ww and ww < iw:
                photo = photo.subsample(max(1, round(iw / ww)))
            elif ww and ww > iw * 1.5:
                photo = photo.zoom(round(ww / iw))
            if photo.width() > self.W - 10 and self.W > 100:
                photo = photo.subsample(-(-photo.width() // int(self.W - 10)))
            self.photos.append(photo)
            w, h = photo.width(), photo.height()
        else:
            alt = a.get("alt", "")
            f = get_font(cs)
            w = ww or max(24, f.measure(alt) + 8)
            h = hh or 20
        return {"t": "img", "text": "", "w": w, "font": get_font(cs), "cs": cs, "asc": h, "desc": 0,
                "lh": h, "nowrap": False, "photo": photo, "alt": a.get("alt", ""), "h": h}

    def control(self, n, out):
        a, cs = n.attrs, dict(n.cs)
        cs["bg"] = "#e6e6e6"
        t = n.tag
        typ = a.get("type", "text").lower()
        if typ == "hidden":
            return
        if t == "button" or typ in ("submit", "button", "reset"):
            txt = text_of(n).strip() if t == "button" else a.get("value", "Verstuur")
            txt = "[ %s ]" % (txt or "knop")
        elif typ == "checkbox":
            txt = "☑" if "checked" in a else "☐"
        elif typ == "radio":
            txt = "◉" if "checked" in a else "○"
        elif t == "select":
            txt = "[ ▾ ]"
        elif t == "textarea":
            txt = "[ %s ]" % (text_of(n)[:30] or "........")
        else:
            val = "•" * len(a.get("value", "")) if typ == "password" else a.get("value") or a.get("placeholder", "")
            txt = "[ %s ]" % (val or "............")
        out.append(self.word(txt, cs))

    def inline_items(self, nodes, out):
        for n in nodes:
            if n.tag is None:
                cs = n.cs
                if cs["white-space"] in ("pre", "pre-wrap", "pre-line"):
                    for k, piece in enumerate(n.text.replace("\t", "    ").split("\n")):
                        if k:
                            out.append(self.word("", cs, "br"))
                        if piece:
                            out.append(self.word(piece, cs))
                else:
                    for tok in TOKRE2.findall(n.text):
                        out.append(self.word(" ", cs, "sp") if tok[0] in WS else self.word(tok, cs))
                continue
            if n.cs["display"] == "none":
                continue
            if n.tag == "br":
                out.append(self.word("", n.cs, "br"))
            elif n.tag == "img":
                out.append(self.image(n))
            elif n.tag in ("input", "button", "select", "textarea"):
                self.control(n, out)
            else:
                self.inline_items(n.children, out)

    def inline_run(self, nodes, x, y, w, pcs):
        items = []
        self.inline_items(nodes, items)
        lines, line, lw = [], [], 0.0

        def end(force=False):
            nonlocal line, lw
            while line and line[-1]["t"] == "sp":
                lw -= line.pop()["w"]
            if line or force:
                lines.append((line, lw))
            line, lw = [], 0.0
        for it in items:
            t = it["t"]
            if t == "br":
                line.append(dict(it, t="strut", w=0))
                end(True)
            elif t == "sp":
                if line:
                    line.append(it)
                    lw += it["w"]
            else:
                if line and not it["nowrap"] and lw + it["w"] > w + 0.5:
                    end()
                line.append(it)
                lw += it["w"]
        end()
        cy = y
        align = pcs["text-align"]
        for line, lw in lines:
            above = below = 0.0
            for it in line:
                hl = (it["lh"] - (it["asc"] + it["desc"])) / 2
                above, below = max(above, it["asc"] + hl), max(below, it["desc"] + hl)
            base = cy + above
            px = x + ((w - lw) / 2 if align == "center" else (w - lw if align == "right" else 0))
            px = max(px, x) if align != "left" else px
            for it in line:
                ix, iw, cs = px, it["w"], it["cs"]
                top = base - it["asc"]
                t = it["t"]
                if t == "img":
                    self.dl.append(("img", ix, top, iw, it["h"], it["photo"], it["alt"]))
                elif t in ("word", "sp"):
                    if cs["bg"]:
                        self.dl.append(("rect", ix, top, ix + iw, base + it["desc"], cs["bg"]))
                    if t == "word":
                        self.dl.append(("text", ix, top, it["text"], it["font"], cs["color"]))
                    deco = cs["text-decoration"]
                    if "underline" in deco:
                        self.dl.append(("line", ix, base + 1.5, ix + iw, base + 1.5, cs["color"]))
                    if "line-through" in deco:
                        self.dl.append(("line", ix, base - it["asc"] * 0.33, ix + iw, base - it["asc"] * 0.33, cs["color"]))
                if cs["href"] and t != "strut":
                    self.links.append((ix, top, ix + iw, base + it["desc"], cs["href"]))
                px += iw
            cy += above + below
        return cy


# ======================================================================
# 5. BROWSER-VENSTER (Tk wordt alleen als tekenvlak gebruikt)
# ======================================================================
def normalize(t):
    t = t.strip()
    if not t:
        return "about:home"
    if re.match(r"^[a-zA-Z][\w+.-]*:", t) and not re.match(r"^[\w.-]+:\d+", t):
        return t
    if os.path.exists(t):
        return Path(t).resolve().as_uri()
    if " " not in t and ("." in t or t.startswith("localhost")):
        return ("http://" if t.startswith("localhost") else "https://") + t
    return "https://duckduckgo.com/html/?q=" + quote(t)


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Browser:
    def __init__(self, start):
        self.root = tk.Tk()
        self.root.title("ScratchBrowser")
        self.root.geometry("1000x720")
        self.hist, self.pos, self.token = [], -1, 0
        self.url, self.doc, self.layout, self.bg = "", None, None, "white"
        self.q = queue.Queue()
        bar = tk.Frame(self.root)
        bar.pack(fill="x")
        for txt, cmd in (("◀", self.back), ("▶", self.forward), ("⟳", self.reload)):
            tk.Button(bar, text=txt, width=3, command=cmd).pack(side="left", padx=1, pady=3)
        self.entry = tk.Entry(bar, font=("Helvetica", 12))
        self.entry.pack(side="left", fill="x", expand=True, padx=4, pady=4)
        self.entry.bind("<Return>", lambda e: self.go(self.entry.get()))
        tk.Button(bar, text="Ga", command=lambda: self.go(self.entry.get())).pack(side="left", padx=3)
        self.status = tk.Label(self.root, anchor="w", text="Klaar", relief="sunken", bd=1)
        self.status.pack(side="bottom", fill="x")
        mid = tk.Frame(self.root)
        mid.pack(fill="both", expand=True)
        self.vsb = tk.Scrollbar(mid, orient="vertical")
        self.vsb.pack(side="right", fill="y")
        self.canvas = c = tk.Canvas(mid, bg="white", highlightthickness=0, yscrollcommand=self.vsb.set)
        c.pack(side="left", fill="both", expand=True)
        self.vsb.config(command=c.yview)
        c.bind("<Configure>", self.on_resize)
        c.bind("<Button-1>", self.on_click)
        c.bind("<Motion>", self.on_motion)
        self.root.bind_all("<MouseWheel>", lambda e: c.yview_scroll(int(-e.delta / 40) or (-1 if e.delta > 0 else 1), "units"))
        self.root.bind_all("<Button-4>", lambda e: c.yview_scroll(-3, "units"))
        self.root.bind_all("<Button-5>", lambda e: c.yview_scroll(3, "units"))
        for key, args in (("<Down>", (1, "units")), ("<Up>", (-1, "units")), ("<Next>", (1, "pages")),
                          ("<Prior>", (-1, "pages")), ("<space>", (1, "pages"))):
            self.root.bind(key, lambda e, a=args: c.yview_scroll(*a) if e.widget is not self.entry else None)
        self.root.bind("<Home>", lambda e: c.yview_moveto(0) if e.widget is not self.entry else None)
        self.root.bind("<End>", lambda e: c.yview_moveto(1) if e.widget is not self.entry else None)
        self.root.bind("<Control-l>", lambda e: (self.entry.focus_set(), self.entry.select_range(0, "end")))
        self.root.bind("<Control-r>", lambda e: self.reload())
        self.root.bind("<Alt-Left>", lambda e: self.back())
        self.root.bind("<Alt-Right>", lambda e: self.forward())
        self.resize_job = None
        self.root.after(40, self.poll)
        self.go(start)

    # ----- navigatie -----
    def go(self, text, push=True):
        url = normalize(text)
        self.token += 1
        self.status.config(text="Laden: " + url)
        self.entry.delete(0, "end")
        self.entry.insert(0, url)
        threading.Thread(target=self.worker, args=(url, push, self.token), daemon=True).start()

    def back(self):
        if self.pos > 0:
            self.pos -= 1
            self.go(self.hist[self.pos], push=False)

    def forward(self):
        if self.pos < len(self.hist) - 1:
            self.pos += 1
            self.go(self.hist[self.pos], push=False)

    def reload(self):
        if self.url:
            self.go(self.url, push=False)

    # ----- achtergrondthread: ophalen, parsen, stijlen -----
    def worker(self, url, push, token):
        final = url
        try:
            final, headers, body = fetch(url)
            ctype = headers.get("content-type", "").lower()
            if ctype.startswith("image/") or body[:4] == b"\x89PNG" or body[:3] == b"GIF":
                text = '<img src="%s">' % final
            else:
                text = decode_text(headers, body)
                if "html" not in ctype and not (not ctype.startswith("text/plain") and text.lstrip()[:1] == "<"):
                    text = "<pre>" + esc(text) + "</pre>"
        except Exception as e:
            text = "<h1>Kan pagina niet laden</h1><p>%s</p><p><code>%s</code></p>" % (esc(url), esc(str(e)))
        try:
            doc = parse_html(text)
            nodes = list(walk(doc))
            sheets = []
            jobs = []
            for n in nodes:
                if n.tag == "style":
                    jobs.append(("txt", text_of(n)))
                elif n.tag == "link" and "stylesheet" in n.attrs.get("rel", "").lower() and n.attrs.get("href") \
                        and "print" not in n.attrs.get("media", "").lower():
                    jobs.append(("url", urljoin(final, n.attrs["href"])))

            def load_css(job):
                kind, val = job
                try:
                    if kind == "txt":
                        return parse_css(val)
                    _, h, b = fetch(val)
                    return parse_css(decode_text(h, b))
                except Exception:
                    return []
            imgs = [n for n in nodes if n.tag == "img" and n.attrs.get("src")][:40]

            def load_img(n):
                try:
                    src = n.attrs["src"]
                    if src.startswith("data:"):
                        data = base64.b64decode(src.split(",", 1)[1])
                    else:
                        _, _, data = fetch(urljoin(final, src))
                    if (data[:4] == b"\x89PNG" or data[:3] == b"GIF") and len(data) < 4_000_000:
                        n.imgdata = data
                except Exception:
                    pass
            with ThreadPoolExecutor(8) as ex:
                sheets = list(ex.map(load_css, jobs))
                list(ex.map(load_img, imgs))
            rules = build_rules(sheets)
            doc.cs = compute_style(doc, ROOT_CS, rules)
            style_tree(doc, rules)
            title = " ".join(text_of(next((n for n in nodes if n.tag == "title"), Node())).split())
            self.q.put((token, final, doc, title, push))
        except Exception as e:
            self.q.put((token, final, None, "Fout: " + str(e), False))

    def poll(self):
        try:
            while True:
                token, final, doc, title, push = self.q.get_nowait()
                if token != self.token:
                    continue
                if doc is None:
                    self.status.config(text=title)
                    continue
                self.url, self.doc = final, doc
                if push:
                    del self.hist[self.pos + 1:]
                    self.hist.append(final)
                    self.pos = len(self.hist) - 1
                self.entry.delete(0, "end")
                self.entry.insert(0, final)
                self.root.title((title or final) + " - ScratchBrowser")
                self.canvas.yview_moveto(0)
                self.relayout()
                self.status.config(text="Klaar")
                frag = urlsplit(final).fragment
                if frag:
                    self.scroll_to(frag)
        except queue.Empty:
            pass
        self.root.after(40, self.poll)

    # ----- layout + tekenen -----
    def on_resize(self, e):
        if self.doc is not None and abs(e.width - self.layout.W) > 2:
            if self.resize_job:
                self.root.after_cancel(self.resize_job)
            self.resize_job = self.root.after(150, self.relayout)

    def relayout(self):
        self.resize_job = None
        if self.doc is None:
            return
        W = max(self.canvas.winfo_width(), 200)
        VP[0], VP[1] = W, max(self.canvas.winfo_height(), 200)
        self.layout = lay = Layout(W)
        self.doc.hb = None
        for n in walk(self.doc):
            n.hb = None
        bottom, mb = lay.block(self.doc, 0, 0, W)
        self.height = bottom + mb
        body = next((c for c in self.doc.children if c.tag == "body"), None)
        self.bg = (body.cs["bg"] if body and body.cs["bg"] else None) or self.doc.cs["bg"] or "white"
        self.paint()

    def paint(self):
        c = self.canvas
        c.delete("all")
        c.configure(bg=self.bg)
        for it in self.layout.dl:
            if it is None:
                continue
            k = it[0]
            if k == "rect":
                c.create_rectangle(it[1], it[2], it[3], it[4], fill=it[5], outline="")
            elif k == "text":
                c.create_text(it[1], it[2], text=it[3], font=it[4].f, fill=it[5], anchor="nw")
            elif k == "line":
                c.create_line(it[1], it[2], it[3], it[4], fill=it[5])
            elif k == "img":
                if it[5] is not None:
                    c.create_image(it[1], it[2], image=it[5], anchor="nw")
                else:
                    c.create_rectangle(it[1], it[2], it[1] + it[3], it[2] + it[4], outline="#999", dash=(3, 3))
                    c.create_text(it[1] + 4, it[2] + 3, text=it[6][:40], anchor="nw", fill="#666", font=("Helvetica", 9))
        c.configure(scrollregion=(0, 0, self.layout.W, max(self.height, c.winfo_height())))

    def link_at(self, e):
        if not self.layout:
            return None
        x, y = self.canvas.canvasx(e.x), self.canvas.canvasy(e.y)
        for x1, y1, x2, y2, href in reversed(self.layout.links):
            if x1 <= x <= x2 and y1 <= y <= y2:
                return href
        return None

    def on_motion(self, e):
        href = self.link_at(e)
        self.canvas.config(cursor="hand2" if href else "")
        if href:
            self.status.config(text=urljoin(self.url, href))

    def on_click(self, e):
        href = self.link_at(e)
        if not href or href.lower().startswith("javascript:"):
            return
        if href.startswith("#"):
            self.scroll_to(href[1:])
        else:
            self.go(urljoin(self.url, href))

    def scroll_to(self, name):
        y = self.layout.anchors.get(name)
        if y is not None and self.height > 0:
            self.canvas.yview_moveto(y / max(self.height, 1))


def main():
    start = sys.argv[1] if len(sys.argv) > 1 else "about:home"
    Browser(start).root.mainloop()


if __name__ == "__main__":
    main()
