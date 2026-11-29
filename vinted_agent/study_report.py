"""Rapport HTML de l'étude de marché : classement des niches et recommandations."""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

from .market_study import NicheStats
from .pricing import eur

BADGE = {"SE CONCENTRER": "buy", "À TESTER": "nego", "ÉVITER": "skip", "DONNÉES INSUFFISANTES": "check"}


def _e(v: object) -> str:
    return html.escape(str(v if v is not None else ""))


def _num(v: float | None, suffix: str = "") -> str:
    return "–" if v is None else f"{v:g}{suffix}".replace(".", ",")


def _money(v: float | None) -> str:
    return "–" if v is None else eur(v)


def _pct(v: float | None) -> str:
    return "–" if v is None else f"{v * 100:.0f} %"


def _hours(v: float | None) -> str:
    if v is None:
        return "–"
    return f"{v:.0f} h" if v < 48 else f"{v / 24:.1f} j".replace(".", ",")


CSS = """
:root{--bg:#f7f5f0;--card:#fff;--ink:#1d1d1b;--muted:#6b6b66;--line:#e4e0d8;--buy:#1f7a4d;--nego:#b86b00;--skip:#8a8a85;--check:#3f5fa8;--bar:#1f7a4d}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--card:#22221f;--ink:#f1efe9;--muted:#a3a29c;--line:#3a3934}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,sans-serif}
header,main{max-width:1200px;margin:0 auto;padding:16px}h1{margin:.2em 0;font-size:1.6rem}h2{font-size:1.15rem;margin:1.4em 0 .5em}
.muted{color:var(--muted);font-size:.9rem}
.top{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px}
.card h3{margin:.3em 0;font-size:1.05rem}.big{font-size:1.6rem;font-weight:700}
.badge{color:#fff;border-radius:6px;padding:2px 8px;font-weight:600;font-size:.78rem;white-space:nowrap}
.buy{background:var(--buy)}.nego{background:var(--nego)}.skip{background:var(--skip)}.check{background:var(--check)}
.wrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:14px}
table{border-collapse:collapse;width:100%;font-size:.88rem}th,td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{position:sticky;top:0;background:var(--card);font-weight:600}td:first-child,th:first-child,td.l{text-align:left}
.bar{display:inline-block;height:8px;border-radius:4px;background:var(--bar);vertical-align:middle;margin-right:6px}
dl{display:grid;grid-template-columns:auto auto;gap:2px 12px;margin:8px 0 0;font-size:.88rem}dt{color:var(--muted)}dd{margin:0;text-align:right;font-weight:600}
"""


def write_study_html(stats: list[NicheStats], path: Path) -> Path:
    focus = [s for s in stats if s.verdict == "SE CONCENTRER"][:5] or [s for s in stats if s.verdict == "À TESTER"][:5]
    cards = "".join(
        f"""<div class="card"><span class="badge {BADGE[s.verdict]}">{_e(s.verdict)}</span>
<h3>{_e(s.name)}</h3><div class="big">{s.score}/100</div><p class="muted">{_e(s.comment)}</p>
<dl><dt>Ventes / jour</dt><dd>{_num(s.sold_per_day)}</dd><dt>Délai de vente</dt><dd>{_hours(s.median_hours_to_sell)}</dd>
<dt>Prix de vente médian</dt><dd>{_money(s.sold_median_price)}</dd><dt>Achat bas (25 %)</dt><dd>{_money(s.buy_price_p25)}</dd>
<dt>Marge possible</dt><dd>{_pct(s.margin_room)}</dd></dl></div>"""
        for s in focus
    )
    rows = "".join(
        f"""<tr><td class="l">{_e(s.name)}</td><td class="l"><span class="badge {BADGE[s.verdict]}">{_e(s.verdict)}</span></td>
<td><span class="bar" style="width:{s.score * 0.6:.0f}px"></span>{s.score}</td><td>{_num(s.sold_per_day)}</td><td>{_num(s.new_per_day)}</td>
<td>{_pct(s.sell_through)}</td><td>{_hours(s.median_hours_to_sell)}</td><td>{_money(s.sold_median_price)}</td>
<td>{_money(s.active_median_price)}</td><td>{_money(s.buy_price_p25)}</td><td>{_pct(s.margin_room)}</td><td>{s.sold}</td><td>{s.runs}</td>
<td class="l">{_e(s.comment)}</td></tr>"""
        for s in stats
    )
    days = max((s.observed_days for s in stats), default=0)
    doc = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Étude de marché Vinted</title><style>{CSS}</style></head><body>
<header><h1>Étude de marché Vinted</h1>
<p class="muted">Mise à jour le {datetime.now().strftime('%d/%m/%Y à %H:%M')} · {len(stats)} niches · {_num(round(days, 1))} jour(s) d'observation.
Une annonce disparue pendant l'étude est comptée comme vendue (quelques-unes sont en réalité retirées par le vendeur).</p></header>
<main>
<h2>Les niches sur lesquelles se concentrer</h2>
<div class="top">{cards or '<p class="muted">Pas encore assez de données : laisse tourner l’étude au moins une journée.</p>'}</div>
<h2>Toutes les niches</h2>
<div class="wrap"><table><thead><tr><th>Niche</th><th>Recommandation</th><th>Score</th><th>Ventes/jour</th><th>Nouvelles/jour</th>
<th>Taux de vente</th><th>Délai de vente</th><th>Prix vendu médian</th><th>Prix en ligne médian</th><th>Achat bas (25 %)</th>
<th>Marge possible</th><th>Ventes vues</th><th>Passages</th><th>Commentaire</th></tr></thead><tbody>{rows}</tbody></table></div>
<h2>Comment lire ce tableau</h2>
<ul class="muted">
<li><b>Ventes/jour</b> : annonces disparues par jour parmi celles observées. C'est un minimum : l'agent ne voit que les pages les plus récentes.</li>
<li><b>Taux de vente</b> : part des annonces publiées pendant l'étude qui sont déjà parties.</li>
<li><b>Prix vendu médian</b> : prix des annonces disparues, plus proche du vrai prix de vente que le prix des annonces en ligne.</li>
<li><b>Marge possible</b> : écart entre le prix de vente médian et un prix d'achat bas (le quart des annonces les moins chères), avant frais.</li>
</ul></main></body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc, encoding="utf-8")
    return path
