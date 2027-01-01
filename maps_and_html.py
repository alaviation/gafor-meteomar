#!/usr/bin/env python3
"""
Mappe SVG e pagine HTML statiche per GAFOR e METEOMAR.
Le pagine incorporano i dati al momento della generazione;
con --serve vengono rigenerate a ogni richiesta (sempre aggiornate).
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from gafor_meteomar import GaforBulletin, GaforEntry, MeteomarBulletin, SeaForecast

# ---------------------------------------------------------------------------
# Colori
# ---------------------------------------------------------------------------

GAFOR_COLORS = {
    "O": ("#22c55e", "#052e16", "Favorevole"),
    "D": ("#facc15", "#422006", "Difficile"),
    "M": ("#fb923c", "#431407", "Marginale"),
    "X": ("#ef4444", "#450a0a", "Critico"),
    "?": ("#64748b", "#0f172a", "N/D"),
}

# severità mare 0..8 → colore
SEA_PALETTE = [
    "#0ea5e9",  # 0 calmo
    "#22c55e",  # 1 quasi calmo
    "#84cc16",  # 2 poco mosso
    "#eab308",  # 3 mosso
    "#f97316",  # 4 molto mosso
    "#ef4444",  # 5 agitato
    "#b91c1c",  # 6+
    "#7f1d1d",
    "#450a0a",
]


def gafor_cat_color(primary: str) -> tuple[str, str, str]:
    m = re.match(r"^([ODMX])", (primary or "?").upper())
    letter = m.group(1) if m else "?"
    return GAFOR_COLORS.get(letter, GAFOR_COLORS["?"])


def sea_color(level: Optional[int], severity: int = 0) -> str:
    if level is not None:
        idx = max(0, min(level, len(SEA_PALETTE) - 1))
        return SEA_PALETTE[idx]
    idx = max(0, min(severity, len(SEA_PALETTE) - 1))
    return SEA_PALETTE[idx]


# ---------------------------------------------------------------------------
# Cartine geografiche condivise
# ---------------------------------------------------------------------------

import map_geometry as geo

_SEVERITY = {"O": 0, "D": 1, "M": 2, "X": 3}


def _map_category(primary: str) -> str:
    """Categoria più severa tra quelle principali della previsione."""
    p = (primary or "").strip().upper()
    if re.fullmatch(r"[ODMX]\d*(?:/[ODMX]\d*)?", p):
        return max(p.split("/"), key=lambda c: _SEVERITY[c[0]])
    # Vecchio formato AAAA: tre categorie consecutive, una per fascia oraria.
    if re.fullmatch(r"(?:[ODMX]\d*)+", p):
        return max(re.findall(r"[ODMX]\d*", p), key=lambda c: _SEVERITY[c[0]])
    return ""


def _entry_category(e: "GaforEntry") -> str:
    cat = _map_category(e.primary)
    if cat:
        return cat
    # Alcune righe riportano soltanto una condizione locale.
    if re.match(r"^(LOC|ISOL|MON|OCNL|COT|CIT|LAN|MAR|VAL)\b", (e.primary or "").upper()):
        cats = [
            c
            for c in re.findall(r"(?<![A-Z0-9])([ODMX]\d*)(?![A-Z0-9])", e.primary.upper())
        ]
        if cats:
            return max(cats, key=lambda c: _SEVERITY[c[0]])
    return ""


def _worst_entries(entries: list["GaforEntry"]) -> str:
    values = [_entry_category(e) for e in entries]
    values = [v for v in values if v]
    if not values:
        return ""
    return max(values, key=lambda c: _SEVERITY[c[0]])


def _base_map(title: str, aria: str, ident: str, marine: bool = False) -> list[str]:
    w, h, total = geo.WIDTH, geo.HEIGHT, geo.TOTAL_HEIGHT
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {total}" '
        f'class="map-svg" role="img" aria-label="{html.escape(aria)}">',
        f"<title>{html.escape(title)}</title>",
        f'<defs><clipPath id="{ident}-clip"><rect width="{w}" height="{h}"/></clipPath></defs>',
        f'<rect width="{w}" height="{total}" fill="#0b1220"/>',
        f'<g clip-path="url(#{ident}-clip)">',
        f'<rect width="{w}" height="{h}" fill="#123047"/>',
        f'<path d="{geo.GRID}" fill="none" stroke="#94a3b8" stroke-opacity=".13" stroke-width=".8"/>',
        f'<path d="{geo.NEIGHBORS}" fill="#29313d" stroke="#526071" stroke-width=".8" stroke-linejoin="round"/>',
        f'<path d="{geo.ITALY}" fill="#64748b" stroke="#cbd5e1" stroke-width="1" stroke-linejoin="round"/>',
    ]
    return parts


def _text(x: float, y: float, value: str, size: float = 11,
          fill: str = "#f8fafc", halo: str = "#0f172a", weight: int = 700) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" '
        f'font-family="system-ui,sans-serif" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" stroke="{halo}" stroke-width="2.2" stroke-linejoin="round" '
        f'paint-order="stroke" pointer-events="none">{html.escape(value)}</text>'
    )


def svg_gafor_map(zone_cats: dict[str, str], title: str = "Zone GAFOR",
                  bulletin: Optional["GaforBulletin"] = None) -> str:
    """zone_cats: '1' -> 'O' | 'D2' | 'M5' | 'X' | ''."""
    from gafor_meteomar import GAFOR_ZONE_NAMES

    parts = _base_map(title, "Cartina zone GAFOR Italia", "gafor")
    labels: list[str] = []
    by_zone: dict[str, list[tuple[str, "GaforEntry"]]] = {}
    if bulletin is not None:
        for e in bulletin.entries:
            for z in e.zones:
                m = re.fullmatch(r"(\d{1,2})([A-Z]*)", z.upper())
                if m:
                    item = (m.group(2), e)
                    bucket = by_zone.setdefault(str(int(m.group(1))), [])
                    if not any(s == item[0] and old is e for s, old in bucket):
                        bucket.append(item)

    for zid, zone in geo.GAFOR.items():
        items = by_zone.get(zid, [])
        sectors = {s for s, _ in items if s}
        axis = None
        if len(sectors) > 1 or (sectors and any(not s for s, _ in items) and len(items) > 1):
            if sectors <= {"N", "S"}:
                axis = ("N", "S")
            elif sectors <= {"E", "W"}:
                axis = ("W", "E")
        elif len(sectors) == 1 and not any(not s for s, _ in items):
            sector = next(iter(sectors))
            if sector in ("N", "S"):
                axis = ("N", "S")
            elif sector in ("E", "W"):
                axis = ("W", "E")

        # Se tutti i settori hanno la stessa condizione, disegna la zona intera.
        if axis and len({e.primary for _, e in items}) == 1:
            covered = set(sectors)
            if not sectors or any(not s for s, _ in items) or set(axis) <= covered:
                axis = None

        views = []
        if axis:
            for sec in axis:
                relevant = [e for s, e in items if not s or s == sec]
                views.append((sec, geo.GAFOR_SECTORS[zid][sec], relevant, _worst_entries(relevant)))
        else:
            views.append(("", zone, [e for _, e in items], zone_cats.get(zid, "")))

        for sec, shape_data, relevant, cat in views:
            fill, _, meaning = gafor_cat_color(cat or "?")
            details = []
            for e in relevant:
                detail = " ".join(v for v in (e.primary, e.rest if e.rest != e.primary else "") if v)
                if detail not in details:
                    details.append(detail)
            tip = f"Zona {zid}{sec} – {GAFOR_ZONE_NAMES[zid]}: " + (" ; ".join(details) if details else (cat or "N/D"))
            parts.append(
                f'<path d="{shape_data["path"]}" fill="{fill}" fill-opacity=".82" '
                f'stroke="#f8fafc" stroke-opacity=".85" stroke-width="1.2" '
                f'{"stroke-dasharray=\"4 2\" " if sec else ""}'
                f'stroke-linejoin="round" class="zone z{zid}" data-zone="{zid}" '
                f'data-sector="{sec}" data-category="{html.escape(cat)}">'
                f"<title>{html.escape(tip)}</title></path>"
            )
        if axis:
            # Contorno esterno continuo; la divisione interna tra settori resta tratteggiata.
            parts.append(
                f'<path d="{zone["path"]}" fill="none" stroke="#f8fafc" '
                'stroke-opacity=".85" stroke-width="1.2" stroke-linejoin="round" pointer-events="none"/>'
            )

        lx, ly = zone["label"]
        lines = []
        if axis:
            for sec, _shape, relevant, cat in views:
                codes = list(dict.fromkeys(
                    e.primary if _map_category(e.primary) else
                    ("LOC " + _entry_category(e) if _entry_category(e) else "N/D")
                    for e in relevant
                ))
                code = codes[0] if len(codes) == 1 else (cat or "N/D")
                lines.append(f"{ {'W': 'O'}.get(sec, sec) }: {code}")
        else:
            codes = list(dict.fromkeys(
                e.primary if _map_category(e.primary) else
                ("LOC " + _entry_category(e) if _entry_category(e) else "N/D")
                for _, e in items
            ))
            if len(codes) == 1:
                lines = codes
            elif len(codes) > 1:
                lines = [zone_cats.get(zid) or "N/D"]
            else:
                lines = [zone_cats.get(zid) or "N/D"]

        radius = 12.5
        if len(lines) > 1:
            ly -= 9
        label = (
            f'<g class="zone-label" pointer-events="none">'
            f'<circle cx="{lx}" cy="{ly}" r="{radius}" fill="#0f172a" '
            f'stroke="#f8fafc" stroke-width="1.5"/>'
            f'<text x="{lx}" y="{ly + .5}" text-anchor="middle" dominant-baseline="middle" '
            f'font-family="system-ui,sans-serif" font-size="12.5" '
            f'font-weight="700" fill="#f8fafc">{html.escape(zid)}</text>'
        )
        for j, line in enumerate(lines):
            label += _text(lx, ly + radius + 12 + j * 12, line, 11 if len(lines)>1 else 12)
        labels.append(label + "</g>")

    # Le zone GAFOR comprendono anche tratti di mare: disegnare le coste sopra i colori.
    parts.append(
        f'<path d="{geo.NEIGHBORS}" fill="none" stroke="#1e293b" stroke-opacity=".65" '
        'stroke-width=".9" stroke-linejoin="round" pointer-events="none"/>'
        f'<path d="{geo.ITALY}" fill="#ffffff" fill-opacity=".16" stroke="#0f172a" stroke-width="1.5" '
        'stroke-linejoin="round" pointer-events="none"/>'
    )
    parts.extend(labels)
    parts.append("</g>")
    h = geo.HEIGHT
    parts.append(
        f'<g transform="translate(14,{h + 20})">'
        '<text x="0" y="0" fill="#94a3b8" font-size="12" font-family="system-ui,sans-serif">'
        "Categorie GAFOR</text>"
    )
    for i, letter in enumerate(("O", "D", "M", "X")):
        fill, _, name = GAFOR_COLORS[letter]
        x = i * 119
        parts.append(
            f'<rect x="{x}" y="13" width="16" height="16" rx="4" fill="{fill}"/>'
            f'<text x="{x + 22}" y="26" fill="#e2e8f0" font-size="12.5" '
            f'font-family="system-ui,sans-serif">{letter} {name}</text>'
        )
    parts.append(
        '<rect x="0" y="42" width="16" height="16" rx="4" fill="#64748b"/>'
        '<text x="22" y="55" fill="#cbd5e1" font-size="12" font-family="system-ui,sans-serif">'
        "N/D: non disponibile</text>"
        '<text x="200" y="55" fill="#cbd5e1" font-size="12" font-family="system-ui,sans-serif">'
        "N / S / E / O: settore della zona</text>"
        "</g></svg>"
    )
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# SVG – mari italiani METEOMAR
# ---------------------------------------------------------------------------

# Alias per match flessibile sul nome area del parser
SEA_ALIASES: dict[str, str] = {
    "MAR LIGURE": "Mar Ligure",
    "MAR DI CORSICA": "Mar Di Corsica",
    "MAR DI SARDEGNA": "Mar Di Sardegna",
    "CANALE DI SARDEGNA": "Canale Di Sardegna",
    "TIRRENO SETTENTRIONALE": "Tirreno Settentrionale",
    "TIRRENO CENTRALE OVEST": "Tirreno Centrale Ovest",
    "TIRRENO CENTRALE EST": "Tirreno Centrale Est",
    "TIRRENO MERIDIONALE OVEST": "Tirreno Meridionale Ovest",
    "TIRRENO MERIDIONALE EST": "Tirreno Meridionale Est",
    "STRETTO DI SICILIA": "Stretto Di Sicilia",
    "IONIO MERIDIONALE": "Ionio Meridionale",
    "IONIO SETTENTRIONALE": "Ionio Settentrionale",
    "ADRIATICO MERIDIONALE": "Adriatico Meridionale",
    "ADRIATICO CENTRALE": "Adriatico Centrale",
    "ADRIATICO SETTENTRIONALE": "Adriatico Settentrionale",
}


def _norm_sea_name(name: str) -> str:
    u = re.sub(r"\s+", " ", name.strip().upper())
    if u in SEA_ALIASES:
        return SEA_ALIASES[u]
    # title-case match
    for k in geo.SEAS:
        if k.upper() == u:
            return k
    return name


def svg_seas_map(
    area_info: dict[str, tuple[Optional[int], int, str]],
    title: str = "Mari italiani – METEOMAR",
) -> str:
    """area_info: canonical name -> (sea_level, severity, tooltip)."""
    parts = _base_map(title, "Cartina mari italiani METEOMAR", "meteomar", marine=True)
    labels: list[str] = []
    for key, sea in geo.SEAS.items():
        lx, ly = sea["label"]
        if key in area_info:
            level, sev, tip = area_info[key]
            fill = sea_color(level, sev)
        else:
            level, sev, tip = None, 0, f"{key}: N/D"
            fill = "#64748b"
        parts.append(
            f'<path d="{sea["path"]}" fill="{fill}" fill-opacity=".86" '
            f'stroke="#0f2740" stroke-width="1.2" stroke-linejoin="round" '
            f'class="sea" data-sea="{html.escape(key)}">'
            f"<title>{html.escape(tip)}</title></path>"
        )
        dark = fill in ("#7f1d1d", "#450a0a")
        lines = sea["short"].split("|")
        for i, line in enumerate(lines):
            y = ly + (i - (len(lines) - 1) / 2) * 13 + 4
            labels.append(
                _text(lx, y, line, 11.5, "#ffffff" if dark else "#0f172a",
                      "#292524" if dark else "#f8fafc")
            )
    parts.append(
        f'<path d="{geo.NEIGHBORS}" fill="#29313d" stroke="#64748b" stroke-width="1" stroke-linejoin="round" pointer-events="none"/>'
        f'<path d="{geo.ITALY}" fill="#cbd5e1" stroke="#f1f5f9" stroke-width="1.1" stroke-linejoin="round" pointer-events="none"/>'
    )
    for name, x, y, dx, dy, anchor in geo.CITIES:
        parts.append(
            f'<circle cx="{x}" cy="{y}" r="2" fill="#1e293b" pointer-events="none"/>'
            f'<text x="{x + dx:.1f}" y="{y + dy:.1f}" text-anchor="{anchor}" '
            f'font-family="system-ui,sans-serif" font-size="9.5" fill="#1e293b" '
            f'pointer-events="none">{html.escape(name)}</text>'
        )
    parts.extend(labels)
    parts.append("</g>")
    parts.append(
        f'<g transform="translate(14,{geo.HEIGHT + 20})">'
        '<text x="0" y="0" fill="#94a3b8" font-size="12" font-family="system-ui,sans-serif">'
        "Stato del mare (Douglas)</text>"
    )
    legend = list(zip(SEA_PALETTE, [
        "calmo", "quasi calmo", "poco mosso", "mosso", "molto mosso",
        "agitato", "molto agitato", "grosso", "molto grosso"
    ]))
    legend.append(("#64748b", "N/D"))
    # Prima riga: 5 elementi; seconda riga: 5 elementi.
    for i, (fill, name) in enumerate(legend):
        x = (i % 5) * 96
        y = 13 + (i // 5) * 29
        parts.append(
            f'<rect x="{x}" y="{y}" width="12" height="12" rx="3" fill="{fill}"/>'
            f'<text x="{x + 16}" y="{y + 10}" fill="#e2e8f0" font-size="10.5" '
            f'font-family="system-ui,sans-serif">{name}</text>'
        )
    parts.append("</g></svg>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# CSS / shell HTML
# ---------------------------------------------------------------------------

CSS = """
:root {
  --bg: #0b1220;
  --panel: #111827;
  --panel2: #1e293b;
  --text: #e2e8f0;
  --muted: #94a3b8;
  --border: #334155;
  --accent: #38bdf8;
  --ok: #16a34a;
  --warn: #ca8a04;
  --caution: #ea580c;
  --bad: #dc2626;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.45;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
header {
  background: linear-gradient(135deg, #0c4a6e 0%, #111827 60%);
  border-bottom: 1px solid var(--border);
  padding: 1rem 1.25rem;
  position: sticky; top: 0; z-index: 10;
}
header .row { display: flex; flex-wrap: wrap; gap: .75rem 1.25rem; align-items: center; justify-content: space-between; }
header h1 { margin: 0; font-size: 1.25rem; letter-spacing: .02em; }
header .meta { color: var(--muted); font-size: .9rem; }
header .meta strong { color: #fde68a; font-weight: 700; }
.stamp {
  display: grid; gap: .25rem;
  background: #0f172a; border: 1px solid var(--border);
  border-radius: 8px; padding: .65rem .85rem; margin: 0 0 1rem;
  font-size: .9rem;
}
.stamp .k { color: var(--muted); }
.stamp .v { color: #f8fafc; font-weight: 600; }
nav { display: flex; gap: .75rem; flex-wrap: wrap; }
nav a {
  background: var(--panel2);
  border: 1px solid var(--border);
  padding: .35rem .75rem;
  border-radius: 999px;
  color: var(--text);
  font-size: .9rem;
}
nav a.active { border-color: var(--accent); color: var(--accent); }
main {
  max-width: 1100px;
  margin: 0 auto;
  padding: 1.25rem;
  display: grid;
  gap: 1.25rem;
}
.grid-2 {
  display: grid;
  grid-template-columns: 1.1fr 1fr;
  gap: 1.25rem;
}
@media (max-width: 860px) {
  .grid-2 { grid-template-columns: 1fr; }
}
.card {
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 1rem 1.1rem;
  box-shadow: 0 8px 24px rgba(0,0,0,.25);
}
.card h2 {
  margin: 0 0 .75rem;
  font-size: 1.05rem;
  color: #f8fafc;
  border-bottom: 1px solid var(--border);
  padding-bottom: .5rem;
}
.map-wrap { background: #0b1220; border-radius: 10px; overflow: hidden; border: 1px solid var(--border); }
.map-svg { width: 100%; height: auto; display: block; }
.zone:hover, .sea:hover { fill-opacity: 1; stroke: #fff; stroke-width: 2.4; }
.legend-inline { display: flex; flex-wrap: wrap; gap: .4rem; margin: .5rem 0 0; }
.badge {
  display: inline-flex; align-items: center; gap: .3rem;
  padding: .15rem .55rem; border-radius: 999px;
  font-size: .8rem; font-weight: 700; color: #0f172a;
}
.badge.o { background: #22c55e; color: #0f172a; }
.badge.d { background: #facc15; }
.badge.m { background: #fb923c; color: #0f172a; }
.badge.x { background: #ef4444; color: #0f172a; }
.badge.unknown { background: #64748b; color: #fff; }
.badge.sea { color: #0f172a; }
.zone-list, .sea-list { list-style: none; margin: 0; padding: 0; }
.zone-list li, .sea-list li {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: .5rem .75rem;
  padding: .65rem 0;
  border-bottom: 1px solid #1f2937;
  align-items: start;
}
.zone-list li:last-child, .sea-list li:last-child { border-bottom: 0; }
.zid {
  display: inline-block;
  min-width: 2.4rem; text-align: center;
  background: #0891b2; color: #041016;
  font-weight: 800; border-radius: 6px; padding: .2rem .35rem;
  font-size: .85rem;
}
.zname { font-weight: 700; color: #f8fafc; }
.zdesc { color: var(--muted); font-size: .9rem; margin-top: .15rem; }
.codes { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .85rem; color: #fde68a; }
pre.raw {
  margin: 0;
  background: #0f172a;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: .85rem 1rem;
  overflow: auto;
  color: #fef3c7;
  font-size: .88rem;
  line-height: 1.4;
  white-space: pre-wrap;
}
.chips { display: flex; flex-wrap: wrap; gap: .35rem; margin: .25rem 0 .35rem; }
.chip {
  font-size: .78rem; font-weight: 700;
  padding: .12rem .5rem; border-radius: 999px;
  background: #334155; color: #f1f5f9;
}
.chip.ok { background: #166534; }
.chip.warn { background: #854d0e; }
.chip.caution { background: #9a3412; }
.chip.bad { background: #991b1b; }
.warn-box {
  border-left: 4px solid var(--ok);
  background: #052e16;
  padding: .6rem .85rem;
  border-radius: 0 8px 8px 0;
  margin: .35rem 0;
  font-size: .92rem;
}
.warn-box.alert {
  border-left-color: var(--bad);
  background: #450a0a;
}
footer {
  max-width: 1100px; margin: 0 auto 2rem;
  padding: 0 1.25rem;
  color: var(--muted); font-size: .85rem;
}
.dot { width: .7rem; height: .7rem; border-radius: 50%; display: inline-block; }
"""


def _esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def _page_shell(
    title: str,
    active: str,
    body: str,
    generated: str,
    source_date: str = "",
    bulletin_label: str = "",
    refresh_seconds: int = 0,
) -> str:
    meta_refresh = ""
    if refresh_seconds and refresh_seconds > 0:
        meta_refresh = f'<meta http-equiv="refresh" content="{int(refresh_seconds)}">'
    nav = f"""
    <nav>
      <a href="gafor.html" class="{'active' if active == 'gafor' else ''}">GAFOR</a>
      <a href="meteomar.html" class="{'active' if active == 'meteomar' else ''}">METEOMAR</a>
      <a href="index.html">Indice</a>
    </nav>"""
    bull = bulletin_label or source_date or "—"
    return f"""<!DOCTYPE html>
<html lang="it">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{_esc(title)} – bollettino Aeronautica Militare">
  <meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
  <meta http-equiv="Pragma" content="no-cache">
  {meta_refresh}
  <title>{_esc(title)}</title>
  <style>{CSS}</style>
</head>
<body>
  <header>
    <div class="row">
      <div>
        <h1>{_esc(title)}</h1>
        <div class="meta">
          Pagina generata: <strong>{_esc(generated)}</strong>
          · Bollettino: <strong>{_esc(bull)}</strong>
        </div>
      </div>
      {nav}
    </div>
  </header>
  <main>
    <div class="stamp">
      <div><span class="k">Pagina rigenerata (GitHub Actions):</span> <span class="v">{_esc(generated)}</span></div>
      <div><span class="k">Bollettino ufficiale usato:</span> <span class="v">{_esc(bull)}</span></div>
      <div><span class="k">Pubblicazione API meteoam:</span> <span class="v">{_esc(source_date or '—')}</span></div>
    </div>
    {body}
  </main>
  <footer>
    Fonte: Servizio Meteorologico Aeronautica Militare (meteoam.it).
    Uso informativo — verificare sempre i bollettini ufficiali prima di volo o navigazione.
    Se «Pagina rigenerata» è vecchia, il cron GitHub non ha ancora girato;
    se è recente ma il bollettino è di stamattina, l’AM non ha ancora pubblicato il successivo.
  </footer>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# GAFOR HTML
# ---------------------------------------------------------------------------

def build_gafor_zone_cats(b: "GaforBulletin") -> dict[str, str]:
    """Mappa numero zona (senza settore) → categoria primaria peggiore."""
    grouped: dict[str, list["GaforEntry"]] = {}
    for e in b.entries:
        for z in e.zones:
            m = re.match(r"(\d+)", z)
            if m:
                grouped.setdefault(str(int(m.group(1))), []).append(e)
    return {z: _worst_entries(entries) for z, entries in grouped.items()}


def render_gafor_html(
    b: "GaforBulletin",
    *,
    refresh_seconds: int = 0,
) -> str:
    from gafor_meteomar import (
        GAFOR_ZONE_NAMES,
        describe_gafor_cond,
        format_validity,
        zone_parts,
        worst_gafor_cat,
    )

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    zone_cats = build_gafor_zone_cats(b)
    svg = svg_gafor_map(zone_cats, bulletin=b)

    # lista zone 1-13
    zone_map: dict[str, "GaforEntry"] = {}
    for e in b.entries:
        for z in e.zones:
            zone_map[z] = e

    # preferisci chiave numerica base
    by_num: dict[str, list[tuple[str, "GaforEntry"]]] = {}
    for z, e in zone_map.items():
        m = re.match(r"(\d+)", z)
        num = str(int(m.group(1))) if m else z
        by_num.setdefault(num, []).append((z, e))

    items = []
    for num in map(str, range(1, 14)):
        name = GAFOR_ZONE_NAMES.get(num, f"Zona {num}")
        entries = by_num.get(num, [])
        if not entries:
            items.append(
                f'<li><span class="zid">Z{int(num):02d}</span>'
                f'<div><div class="zname">{_esc(name)}</div>'
                f'<div class="zdesc">Non esplicitata nel messaggio (coperta da range)</div></div></li>'
            )
            continue
        # unifica se stessa entry
        seen = set()
        for z, e in sorted(entries, key=lambda t: t[0]):
            if id(e) in seen and z == num:
                continue
            seen.add(id(e))
            zid, geo = zone_parts(z)
            letter = (_entry_category(e) or "?")[:1].upper()
            cls = letter.lower() if letter in "ODMX" else "unknown"
            desc = describe_gafor_cond(e.primary, e.rest)
            codes = f'<div class="codes">{_esc(e.rest)}</div>' if e.rest and e.rest != e.primary else ""
            items.append(
                f'<li><span class="zid">{_esc(zid)}</span>'
                f'<div>'
                f'<div class="zname">{_esc(geo)} '
                f'<span class="badge {cls}">{_esc(e.primary or "?")}</span></div>'
                f'<div class="zdesc">{_esc(desc)}</div>{codes}'
                f"</div></li>"
            )

    worst = worst_gafor_cat(b.entries)
    wfill, _, wname = gafor_cat_color(worst)
    meta_bits = []
    if b.origin:
        meta_bits.append(f"centro { _esc(b.origin) }")
    if b.validity:
        meta_bits.append(f"validità { _esc(format_validity(b.validity)) }")
    meta = " · ".join(meta_bits)

    body = f"""
    <div class="card">
      <h2>Sintesi</h2>
      <p style="margin:0">{meta}</p>
      <p>Condizione più severa:
        <span class="badge" style="background:{wfill};color:#0f172a">{_esc(worst)} {_esc(wname)}</span>
      </p>
      <div class="legend-inline">
        <span class="badge o">O Favorevole</span>
        <span class="badge d">D Difficile</span>
        <span class="badge m">M Marginale</span>
        <span class="badge x">X Critico</span>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h2>Cartina zone GAFOR</h2>
        <div class="map-wrap">{svg}</div>
        <p style="color:var(--muted);font-size:.85rem;margin:.6rem 0 0">
          Zone ricostruite dalla mappa ufficiale AM (Istr. MET 38/87).
          Settori distinti quando le condizioni differiscono. Le previsioni
          composte usano il colore della categoria più severa.
        </p>
      </div>
      <div class="card">
        <h2>Decodifica per zona</h2>
        <ul class="zone-list">
          {''.join(items)}
        </ul>
      </div>
    </div>

    <div class="card">
      <h2>Testo ufficiale (RAW)</h2>
      <p style="color:var(--muted);font-size:.85rem;margin-top:0">{_esc(b.source_name or '')}</p>
      <pre class="raw">{_esc(b.raw.strip())}</pre>
    </div>
    """
    validity = format_validity(b.validity) if b.validity else ""
    bull = f"GAFOR validità {validity}" if validity else (b.header or "GAFOR")
    if b.issued:
        bull += f" · testata {b.issued}"

    return _page_shell(
        "GAFOR · Italia",
        "gafor",
        body,
        generated,
        source_date=b.source_date or "",
        bulletin_label=bull,
        refresh_seconds=refresh_seconds,
    )


# ---------------------------------------------------------------------------
# METEOMAR HTML
# ---------------------------------------------------------------------------

def render_meteomar_html(
    b: "MeteomarBulletin",
    *,
    refresh_seconds: int = 0,
) -> str:
    from gafor_meteomar import _area_severity

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    area_info: dict[str, tuple[Optional[int], int, str]] = {}
    for a in b.areas:
        key = _norm_sea_name(a.area)
        sev = _area_severity(a)
        tip = f"{a.area}: {a.sea_label or '—'} · vento {a.wind_dir or ''} {a.wind_bf or '—'} Bft"
        area_info[key] = (a.sea_level, sev, tip)

    svg = svg_seas_map(area_info)

    warns = []
    for w in b.warnings:
        alert = not re.search(r"\bNIL\b", w, re.I)
        cls = "warn-box alert" if alert else "warn-box"
        warns.append(f'<div class="{cls}">{_esc(w)}</div>')
    if not warns:
        warns.append('<div class="warn-box">Nessun avviso decodificato</div>')

    def chip_class(kind: str) -> str:
        return {"ok": "ok", "warn": "warn", "caution": "caution", "bad": "bad"}.get(kind, "")

    items = []
    for a in sorted(b.areas, key=lambda x: (-_area_severity(x), x.area)):
        sev = _area_severity(a)
        if sev >= 5:
            dot = "var(--bad)"
        elif sev >= 3:
            dot = "var(--caution)"
        elif sev >= 2:
            dot = "var(--warn)"
        else:
            dot = "var(--ok)"
        chips = []
        if a.wind_bf is not None:
            k = "ok" if a.wind_bf <= 3 else ("warn" if a.wind_bf == 4 else ("caution" if a.wind_bf <= 6 else "bad"))
            chips.append(
                f'<span class="chip {k}">{_esc((a.wind_dir or "Vento") + " " + str(a.wind_bf) + " Bft")}</span>'
            )
        if a.sea_label:
            k = "ok" if (a.sea_level or 0) <= 2 else ("warn" if (a.sea_level or 0) == 3 else "caution")
            if (a.sea_level or 0) >= 5:
                k = "bad"
            chips.append(f'<span class="chip {k}">{_esc(a.sea_label)}</span>')
        if a.vis_label:
            k = "ok" if (a.vis_level or 0) >= 4 else ("warn" if (a.vis_level or 0) == 3 else "bad")
            chips.append(f'<span class="chip {k}">vis. {_esc(a.vis_label)}</span>')
        if a.has_storm:
            chips.append('<span class="chip bad">temporali</span>')
        elif a.has_rain:
            chips.append('<span class="chip warn">pioggia</span>')
        if a.has_fog:
            chips.append('<span class="chip caution">nebbia/foschia</span>')
        trend = (
            f'<div class="zdesc"><strong>Tendenza:</strong> {_esc(a.trend)}</div>'
            if a.trend
            else ""
        )
        items.append(
            f'<li><span class="dot" style="background:{dot};margin-top:.45rem"></span>'
            f'<div><div class="zname">{_esc(a.area)}</div>'
            f'<div class="chips">{"".join(chips)}</div>'
            f'<div class="zdesc">{_esc(a.text)}</div>{trend}</div></li>'
        )

    extended = ""
    if b.extended:
        lis = "".join(f"<li style='margin:.35rem 0'>{_esc(e)}</li>" for e in b.extended)
        extended = f"""
        <div class="card">
          <h2>Tendenza vento/mare (12 h successive)</h2>
          <ul style="padding-left:1.1rem;color:var(--muted)">{lis}</ul>
        </div>"""

    body = f"""
    <div class="card">
      <h2>Sintesi</h2>
      <p style="margin:0 0 .35rem"><strong>{_esc(b.header)}</strong></p>
      <p style="margin:0;color:var(--muted)">
        {_esc(b.issued_line)}
        {f' · valido fino a {_esc(b.valid_until)}' if b.valid_until else ''}
      </p>
    </div>

    <div class="card">
      <h2>Avvisi</h2>
      {''.join(warns)}
    </div>

    {f'<div class="card"><h2>Situazione sinottica</h2><p style="margin:0">{_esc(b.situation)}</p></div>' if b.situation else ''}

    <div class="grid-2">
      <div class="card">
        <h2>Cartina mari italiani</h2>
        <div class="map-wrap">{svg}</div>
        <p style="color:var(--muted);font-size:.85rem;margin:.6rem 0 0">
          Aree marine METEOMAR indicative. Colore = stato del mare.
        </p>
      </div>
      <div class="card">
        <h2>Previsione per mare</h2>
        <ul class="sea-list">
          {''.join(items) if items else '<li>Nessuna area decodificata</li>'}
        </ul>
      </div>
    </div>

    {extended}

    <div class="card">
      <h2>Testo ufficiale (RAW)</h2>
      <p style="color:var(--muted);font-size:.85rem;margin-top:0">{_esc(b.source_name or '')}</p>
      <pre class="raw">{_esc(b.raw.strip())}</pre>
    </div>
    """
    bull = b.header or "METEOMAR"
    if b.issued_line:
        bull = f"{b.header} · {b.issued_line}"

    return _page_shell(
        "METEOMAR · Mari Italia",
        "meteomar",
        body,
        generated,
        source_date=b.source_date or "",
        bulletin_label=bull,
        refresh_seconds=refresh_seconds,
    )


def render_index_html(
    gafor: Optional["GaforBulletin"],
    meteo: Optional["MeteomarBulletin"],
    *,
    refresh_seconds: int = 0,
) -> str:
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    g_meta = (gafor.source_date if gafor else "—")
    m_meta = (meteo.source_date if meteo else "—")
    body = f"""
    <div class="card">
      <h2>Bollettini Aeronautica Militare</h2>
      <p>Pagine statiche generate dai messaggi ufficiali GAFOR e METEOMAR.</p>
      <ul>
        <li><a href="gafor.html"><strong>GAFOR</strong></a> — aviazione generale (zone 1–13)
          <span style="color:var(--muted)"> · aggiornato { _esc(str(g_meta)) }</span></li>
        <li><a href="meteomar.html"><strong>METEOMAR</strong></a> — mari e venti
          <span style="color:var(--muted)"> · aggiornato { _esc(str(m_meta)) }</span></li>
      </ul>
      <p style="color:var(--muted);font-size:.9rem">
        Per tenerle sempre aggiornate: esegui periodicamente
        <code>python3 gafor_meteomar.py --html</code>
        oppure avvia <code>python3 gafor_meteomar.py --serve</code>
        (rigenera i dati a ogni visita).
      </p>
    </div>
    """
    return _page_shell(
        "Bollettini GAFOR & METEOMAR",
        "index",
        body,
        generated,
        refresh_seconds=refresh_seconds,
    )


def write_html_pages(
    out_dir: Path,
    gafor: Optional["GaforBulletin"],
    meteo: Optional["MeteomarBulletin"],
    *,
    refresh_seconds: int = 0,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    if gafor is not None:
        p = out_dir / "gafor.html"
        p.write_text(render_gafor_html(gafor, refresh_seconds=refresh_seconds), encoding="utf-8")
        written.append(p)
    if meteo is not None:
        p = out_dir / "meteomar.html"
        p.write_text(render_meteomar_html(meteo, refresh_seconds=refresh_seconds), encoding="utf-8")
        written.append(p)
    p = out_dir / "index.html"
    p.write_text(render_index_html(gafor, meteo, refresh_seconds=refresh_seconds), encoding="utf-8")
    written.append(p)
    return written
