"""Rapport HTML (à ouvrir dans le navigateur) et export CSV des opportunités."""

from __future__ import annotations

import csv
import html
from datetime import datetime
from pathlib import Path

from .agent import SearchResult
from .negotiation import bundles
from .scoring import Opportunity

BADGE = {"ACHETER": "buy", "NÉGOCIER": "nego", "IGNORER": "skip", "À VÉRIFIER": "check"}


def _eur(v: float | None) -> str:
    return "–" if v is None else f"{v:,.2f} €".replace(",", " ").replace(".", ",")


def _pct(v: float | None) -> str:
    return "–" if v is None else f"{v * 100:.0f} %"


def _e(text: object) -> str:
    return html.escape(str(text or ""))


def _card(opp: Opportunity, new: bool) -> str:
    lst, ev = opp.listing, opp.evaluation
    flags = "".join(f'<li class="flag">{_e(f)}</li>' for f in opp.flags)
    ai = ""
    if opp.ai:
        defects = ", ".join(opp.ai.get("defects") or []) or "aucun"
        questions = "".join(f"<li>{_e(q)}</li>" for q in opp.ai.get("questions_for_seller") or [])
        ai = (
            f'<div class="ai"><b>Analyse IA</b> · contrefaçon : {_e(opp.ai.get("authenticity_risk"))}'
            f' · attrait : {_e(opp.ai.get("resale_appeal"))}/10'
            f' · revente estimée : {_eur(opp.ai.get("estimated_resale_price"))}'
            f"<br>État visible : {_e(opp.ai.get('visible_condition'))}<br>Défauts : {_e(defects)}"
            f"<br><i>{_e(opp.ai.get('verdict'))}</i>"
            f"{f'<ul>{questions}</ul>' if questions else ''}</div>"
        )
    message = (
        f'<div class="msg"><textarea readonly rows="3">{_e(opp.message)}</textarea>'
        f'<button onclick="navigator.clipboard.writeText(this.previousElementSibling.value)">Copier</button></div>'
        if opp.decision == "NÉGOCIER"
        else ""
    )
    seller = lst.seller
    rep = f"{seller.feedback_reputation * 5:.1f}/5 ({seller.feedback_count} avis)" if seller.feedback_reputation is not None else "non vérifié"
    img = f'<img src="{_e(lst.photo_url)}" alt="" loading="lazy">' if lst.photo_url else '<div class="noimg"></div>'
    return f"""
<article class="card" data-decision="{_e(opp.decision)}">
  <a href="{_e(lst.url)}" target="_blank" rel="noopener">{img}</a>
  <div class="body">
    <div class="top"><span class="badge {BADGE.get(opp.decision, 'check')}">{_e(opp.decision)}</span>
      <span class="score">{opp.score}/100</span>{' <span class="new">nouveau</span>' if new else ''}</div>
    <h3><a href="{_e(lst.url)}" target="_blank" rel="noopener">{_e(lst.title)}</a></h3>
    <p class="meta">{_e(lst.brand)} · {_e(lst.size)} · {_e(lst.condition)} · ♥ {lst.favourite_count} · vendeur {_e(rep)}</p>
    <table>
      <tr><td>Prix affiché</td><td>{_eur(lst.price)}</td><td>Coût total</td><td>{_eur(ev.total_cost)}</td></tr>
      <tr><td>Revente estimée</td><td>{_eur(ev.resale_price)}</td><td>Bénéfice</td><td>{_eur(ev.profit)} ({_pct(ev.roi)})</td></tr>
      <tr><td>Prix max d'achat</td><td>{_eur(ev.max_price)}</td><td>Offre conseillée</td><td>{_eur(ev.offer_price)}</td></tr>
      {f'<tr><td colspan="2">Bénéfice si offre acceptée</td><td colspan="2">{_eur(ev.offer_profit)}</td></tr>' if ev.offer_price else ''}
    </table>
    <p class="reason">{_e(ev.reason)}</p>
    {f'<ul class="flags">{flags}</ul>' if flags else ''}
    {ai}{message}
  </div>
</article>"""


CSS = """
:root{--bg:#f7f5f0;--card:#fff;--ink:#1d1d1b;--muted:#6b6b66;--line:#e4e0d8;--buy:#1f7a4d;--nego:#b86b00;--skip:#8a8a85;--check:#3f5fa8;--flag:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--card:#22221f;--ink:#f1efe9;--muted:#a3a29c;--line:#3a3934}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,sans-serif}
header,main{max-width:1200px;margin:0 auto;padding:16px}h1{margin:.2em 0;font-size:1.6rem}
.summary{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}.pill{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:4px 12px}
.filters button{margin:4px 4px 0 0;padding:6px 12px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}
.filters button.on{outline:2px solid var(--ink)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden;display:flex;flex-direction:column}
.card img,.noimg{width:100%;height:220px;object-fit:cover;background:var(--line);display:block}.body{padding:12px}
.card h3{font-size:1rem;margin:6px 0}.card h3 a{color:inherit}.meta,.reason{color:var(--muted);font-size:.85rem;margin:4px 0}
.top{display:flex;gap:8px;align-items:center}.badge{color:#fff;border-radius:6px;padding:2px 8px;font-weight:600;font-size:.8rem}
.buy{background:var(--buy)}.nego{background:var(--nego)}.skip{background:var(--skip)}.check{background:var(--check)}
.score{font-weight:700}.new{font-size:.75rem;border:1px solid var(--buy);color:var(--buy);border-radius:6px;padding:1px 6px}
table{width:100%;border-collapse:collapse;font-size:.85rem;margin:6px 0}td{padding:3px 4px;border-top:1px solid var(--line)}td:nth-child(even){text-align:right;font-weight:600;white-space:nowrap}
.flags{padding-left:18px;margin:6px 0}.flag{color:var(--flag);font-size:.85rem}
.ai{background:var(--bg);border-radius:8px;padding:8px;font-size:.85rem;margin-top:6px}
.msg{display:flex;gap:6px;margin-top:8px}.msg textarea{flex:1;font:inherit;font-size:.8rem;border:1px solid var(--line);border-radius:8px;padding:6px;background:var(--bg);color:var(--ink)}
.msg button{border:0;border-radius:8px;background:var(--nego);color:#fff;padding:0 10px;cursor:pointer}
section.bundle{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px;margin-bottom:12px}
"""

JS = """
document.querySelectorAll('.filters button').forEach(b=>b.onclick=()=>{
  document.querySelectorAll('.filters button').forEach(x=>x.classList.toggle('on',x===b));
  const f=b.dataset.f;document.querySelectorAll('.card').forEach(c=>{
    c.style.display=(f==='all'||(f==='good'&&['ACHETER','NÉGOCIER'].includes(c.dataset.decision))||c.dataset.decision===f)?'':'none'});
});
document.querySelector('.filters button[data-f=good]')?.click();
"""


def write_html(results: list[SearchResult], path: Path) -> Path:
    all_opps = [o for r in results for o in r.opportunities]
    counts = {d: sum(1 for o in all_opps if o.decision == d) for d in BADGE}
    summary = "".join(
        f'<span class="pill"><b>{_e(r.name)}</b> · médiane marché {_eur(r.market_median)} ({r.market_sample} comparables) · '
        f'{sum(1 for o in r.opportunities if o.decision in ("ACHETER", "NÉGOCIER"))} opportunités</span>'
        for r in results
    )
    bundle_html = ""
    for b in bundles(all_opps):
        bundle_html += (
            f'<section class="bundle"><b>Lot possible chez {_e(b["seller"])}</b> : {b["count"]} articles, '
            f'{_eur(b["total_price"])} au total, offre conseillée {_eur(b["target_price"])} (une seule livraison).'
            f'<div class="msg"><textarea readonly rows="3">{_e(b["message"])}</textarea>'
            f'<button onclick="navigator.clipboard.writeText(this.previousElementSibling.value)">Copier</button></div></section>'
        )
    new_ids = set().union(*(r.new_ids for r in results)) if results else set()
    cards = "".join(_card(o, o.listing.id in new_ids) for o in sorted(all_opps, key=lambda o: -o.score))
    filters = (
        '<button data-f="good">À saisir</button><button data-f="ACHETER">Acheter</button>'
        '<button data-f="NÉGOCIER">Négocier</button><button data-f="À VÉRIFIER">À vérifier</button>'
        '<button data-f="all">Tout</button>'
    )
    doc = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Rapport Vinted</title><style>{CSS}</style></head>
<body><header><h1>Opportunités Vinted</h1>
<p class="meta">Scan du {datetime.now().strftime('%d/%m/%Y à %H:%M')} · {counts['ACHETER']} à acheter · {counts['NÉGOCIER']} à négocier · {counts['IGNORER']} ignorées · {counts['À VÉRIFIER']} à vérifier</p>
<div class="summary">{summary}</div><div class="filters">{filters}</div></header>
<main>{bundle_html}<div class="grid">{cards}</div></main><script>{JS}</script></body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc, encoding="utf-8")
    return path


def write_csv(results: list[SearchResult], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:  # BOM : Excel lit correctement les accents
        w = csv.writer(fh, delimiter=";")
        w.writerow(["recherche", "decision", "score", "titre", "marque", "taille", "etat", "prix", "cout_total",
                    "revente_estimee", "benefice", "rentabilite", "prix_max", "offre", "benefice_si_offre", "alertes", "lien"])
        for r in results:
            for o in r.opportunities:
                ev, l = o.evaluation, o.listing
                w.writerow([r.name, o.decision, o.score, l.title, l.brand, l.size, l.condition, l.price, ev.total_cost,
                            ev.resale_price, ev.profit, ev.roi, ev.max_price, ev.offer_price, ev.offer_profit,
                            " | ".join(o.flags), l.url])
    return path
