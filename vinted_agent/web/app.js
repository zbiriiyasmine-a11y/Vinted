"use strict";

// --- outils ----------------------------------------------------------------
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf2 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nf1 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
const eur = (v) => (v == null ? "–" : `${nf2.format(v)} €`);
const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)} %`);
const num = (v) => (v == null ? "–" : nf1.format(v));
const hours = (h) => (h == null ? "–" : h < 48 ? `${Math.round(h)} h` : `${nf1.format(h / 24)} j`);
const BADGE = { "ACHETER": "buy", "NÉGOCIER": "nego", "À VÉRIFIER": "check", "IGNORER": "skip", "SE CONCENTRER": "buy", "À TESTER": "nego", "ÉVITER": "skip", "DONNÉES INSUFFISANTES": "check" };

function relTime(iso, future = false) {
  if (!iso) return "–";
  const diff = (new Date(iso) - Date.now()) / 60000 * (future ? 1 : -1);
  if (diff < 1) return future ? "dans un instant" : "à l'instant";
  if (diff < 60) return `${future ? "dans" : "il y a"} ${Math.round(diff)} min`;
  const h = Math.floor(diff / 60), m = Math.round(diff % 60);
  if (h < 24) return `${future ? "dans" : "il y a"} ${h} h${m ? ` ${String(m).padStart(2, "0")}` : ""}`;
  return `${future ? "dans" : "il y a"} ${Math.round(h / 24)} j`;
}

async function api(path, options = {}) {
  let res;
  try {
    res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
    body: options.body && typeof options.body !== "string" ? JSON.stringify(options.body) : options.body,
    });
  } catch (_) {
    throw new Error("L'agent ne répond pas. Vérifie qu'il est toujours ouvert : relance l'app « Agent Vinted ».");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Erreur ${res.status}`);
  return data;
}

let toastTimer;
function toast(text) {
  let el = $(".toast");
  if (!el) { el = document.createElement("div"); el.className = "toast"; el.setAttribute("role", "status"); document.body.append(el); }
  el.textContent = text;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
}

function openDialog(title, bodyHtml, buttons = []) {
  const dlg = $("#dlg");
  $("#dlg-title").textContent = title;
  $("#dlg-body").innerHTML = bodyHtml;
  $("#dlg-foot").innerHTML = buttons.map((b, i) => `<button class="btn ${b.primary ? "primary" : ""} ${b.danger ? "danger" : ""}" value="${i}" type="${b.submit ? "submit" : "button"}" data-i="${i}">${esc(b.label)}</button>`).join("");
  return new Promise((resolve) => {
    $$("#dlg-foot button").forEach((btn) => btn.addEventListener("click", (e) => {
      const b = buttons[+btn.dataset.i];
      if (b.validate && !b.validate()) { e.preventDefault(); return; }
      e.preventDefault();
      const values = Object.fromEntries(new FormData($("#dlg-form")).entries());
      $$("#dlg-form input[type=checkbox]").forEach((c) => { values[c.name] = c.checked; });
      dlg.close();
      resolve({ action: b.value ?? i, values });
    }));
    dlg.addEventListener("close", () => resolve({ action: null }), { once: true });
    dlg.showModal();
  });
}

// --- état ------------------------------------------------------------------
const state = { view: "etude", status: null, study: null, deals: [], dealFilter: "good", dealNiche: "", purchases: null, purchaseFilter: "", settings: null, studySort: null };

// --- navigation ------------------------------------------------------------
function show(view) {
  state.view = view;
  $$(".tab").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.view === view)));
  $$(".view").forEach((v) => v.classList.toggle("hidden", v.id !== `view-${view}`));
  try { localStorage.setItem("vue", view); } catch (_) { /* navigation privée */ }
  refreshView();
  window.scrollTo({ top: 0 });
}
$$(".tab").forEach((t) => t.addEventListener("click", () => show(t.dataset.view)));

async function refreshView() {
  try {
    if (state.view === "etude") await loadStudy();
    if (state.view === "affaires") await loadDeals();
    if (state.view === "achats") await loadPurchases();
    if (state.view === "reglages" && !$("#dlg").open && !document.activeElement?.closest("#settings-form")) await loadSettings();
  } catch (err) { console.error(err); }
}

// --- statut des tâches ----------------------------------------------------
async function loadStatus() {
  try { state.status = await api("/api/status"); } catch (_) { return; }
  const c = state.status.deals_count;
  $("#deals-count").textContent = c;
  $("#deals-count").classList.toggle("hidden", !c);
  renderControl("etude", "#study-control", {
    on: "Collecte en cours", off: "Collecte arrêtée",
    hint: "Lance la collecte et laisse l'agent tourner 3 à 7 jours pour des chiffres fiables.",
    start: "Démarrer la collecte", stop: "Arrêter", now: "Passage maintenant",
  });
  renderControl("affaires", "#deals-control", {
    on: "Surveillance active", off: "Surveillance arrêtée",
    hint: "Active la surveillance pour être prévenue dès qu'une annonce rentable apparaît.",
    start: "Activer la surveillance", stop: "Arrêter", now: "Chercher maintenant",
  });
}

function renderControl(name, sel, labels) {
  const job = state.status.jobs[name];
  const el = $(sel);
  const meta = [];
  if (job.busy) meta.push(`<span>En cours : ${esc(job.progress || "…")}</span>`);
  if (job.last_run) meta.push(`<span>Dernier passage ${relTime(job.last_run)}</span>`);
  if (job.next_run && !job.busy) meta.push(`<span>Prochain ${relTime(job.next_run, true)}</span>`);
  if (job.last_summary && !job.busy) meta.push(`<span>${esc(job.last_summary)}</span>`);
  el.innerHTML = `
    <div>
      <div class="status-line"><span class="dot ${job.running || job.busy ? "on" : ""} ${job.busy ? "busy" : ""}"></span>${job.running ? labels.on : job.busy ? "Passage en cours" : labels.off}</div>
      <div class="meta">${meta.join("") || `<span>${labels.hint}</span>`}</div>
      ${job.last_error ? `<div class="alert error" style="margin-top:8px">${esc(job.last_error)}</div>` : ""}
    </div>
    <div class="row">
      <button class="btn" data-act="now" ${job.busy ? "disabled" : ""}>${labels.now}</button>
      ${job.running ? `<button class="btn" data-act="stop">${labels.stop}</button>` : `<button class="btn primary" data-act="start">${labels.start}</button>`}
    </div>`;
  $$("button[data-act]", el).forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      state.status.jobs = await api(`/api/jobs/${name}/${b.dataset.act}`, { method: "POST" });
      toast({ start: "C'est parti !", stop: "Arrêté", now: "Passage lancé" }[b.dataset.act]);
    } catch (err) { toast(err.message); }
    setTimeout(loadStatus, 400);
  }));
}

// --- étude de marché --------------------------------------------------------
const STUDY_COLS = [
  ["name", "Niche", "l"], ["verdict", "Recommandation", "l"], ["score", "Score"], ["sold_per_day", "Ventes/jour"],
  ["median_hours_to_sell", "Délai de vente"], ["sell_through", "Taux de vente"], ["sold_median_price", "Prix vendu médian"],
  ["buy_price_p25", "Achat bas"], ["margin_room", "Marge possible"], ["new_per_day", "Nouvelles/jour"], ["sold", "Ventes vues"],
];

async function loadStudy() {
  state.study = await api("/api/study");
  renderStudy();
}

function renderStudy() {
  const { niches, observed_days, runs } = state.study;
  const el = $("#study-content");
  if (!runs) {
    el.innerHTML = `<div class="card empty"><h3>Pas encore de données</h3>
      <p>Commence par vérifier la connexion à Vinted, puis démarre la collecte. L'agent relève les annonces de tes niches toutes les 2 heures et repère celles qui se vendent. Les premiers chiffres arrivent après une journée environ.</p>
      <button class="btn primary" id="empty-diag">Vérifier la connexion</button></div>`;
    $("#empty-diag").addEventListener("click", runDiagnostic);
    return;
  }
  const ready = niches.filter((n) => n.verdict !== "DONNÉES INSUFFISANTES");
  const focus = ready.filter((n) => n.verdict === "SE CONCENTRER").slice(0, 6);
  const shown = focus.length ? focus : ready.filter((n) => n.verdict === "À TESTER").slice(0, 3);
  const cards = shown.map((n) => `
    <div class="card niche-card">
      <div class="row"><span class="badge ${BADGE[n.verdict]}">${esc(n.verdict)}</span><span class="spacer"></span><span class="score">${n.score}</span></div>
      <h3 style="margin-top:6px">${esc(n.name)}</h3>
      <div class="meter"><span style="width:${n.score}%"></span></div>
      <div class="muted small">${esc(n.comment)}</div>
      <dl class="facts">
        <dt>Ventes par jour</dt><dd>${num(n.sold_per_day)}</dd>
        <dt>Délai de vente</dt><dd>${hours(n.median_hours_to_sell)}</dd>
        <dt>Prix de vente médian</dt><dd>${eur(n.sold_median_price)}</dd>
        <dt>Achat bas (25 % les moins chers)</dt><dd>${eur(n.buy_price_p25)}</dd>
        <dt>Marge possible avant frais</dt><dd>${pct(n.margin_room)}</dd>
      </dl>
      <div class="row" style="margin-top:12px"><button class="btn small" data-watch="${esc(n.name)}">Surveiller les bonnes affaires</button></div>
    </div>`).join("");

  let rows = [...niches];
  if (state.studySort) {
    const [key, dir] = state.studySort;
    rows.sort((a, b) => {
      const x = a[key], y = b[key];
      if (x == null) return 1; if (y == null) return -1;
      return (typeof x === "string" ? x.localeCompare(y) : x - y) * dir;
    });
  }
  const fmt = { score: String, sold_per_day: num, median_hours_to_sell: hours, sell_through: pct, sold_median_price: eur, buy_price_p25: eur, margin_room: pct, new_per_day: num, sold: String };
  const table = `<div class="table-wrap"><table><thead><tr>${STUDY_COLS.map(([k, label, cls]) => `<th class="${cls || ""} ${state.studySort?.[0] === k ? "sorted" : ""}" data-sort="${k}">${label}${state.studySort?.[0] === k ? (state.studySort[1] > 0 ? " ↑" : " ↓") : ""}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((n) => `<tr>${STUDY_COLS.map(([k, , cls]) => k === "verdict"
      ? `<td class="l"><span class="badge ${BADGE[n.verdict]}">${esc(n.verdict)}</span></td>`
      : `<td class="${cls || ""}">${cls ? esc(n[k]) : fmt[k](n[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;

  el.innerHTML = `
    <div class="stack">
      <p class="muted small" style="margin:0">${nf1.format(observed_days)} jour(s) d'observation · ${runs} passage(s). Une annonce qui disparaît est comptée comme vendue (quelques-unes sont en réalité retirées par leur vendeur). ${observed_days < 3 ? "<b>Les chiffres se fiabilisent après 3 jours.</b>" : ""}</p>
      <h2>Les niches sur lesquelles te concentrer</h2>
      ${cards ? `<div class="grid">${cards}</div>` : `<div class="card muted">Pas encore assez de ventes observées pour recommander une niche. Laisse la collecte tourner.</div>`}
      <h2 style="margin-top:8px">Toutes les niches</h2>
      ${table}
    </div>`;
  $$("th[data-sort]", el).forEach((th) => th.addEventListener("click", () => {
    const k = th.dataset.sort;
    state.studySort = state.studySort?.[0] === k ? [k, -state.studySort[1]] : [k, typeof niches[0]?.[k] === "string" ? 1 : -1];
    renderStudy();
  }));
  $$("button[data-watch]", el).forEach((b) => b.addEventListener("click", () => watchNiche(b.dataset.watch)));
}

async function watchNiche(name) {
  const settings = state.settings || await api("/api/settings");
  const niche = settings.niches.find((n) => n.name === name);
  if (!niche) return;
  const stats = state.study?.niches.find((n) => n.name === name);
  const r = await editNiche({ ...niche, affaires: true, resale_price: niche.resale_price ?? stats?.sold_median_price ?? "" }, "Surveiller cette niche");
  if (r) toast("Niche surveillée. Active la surveillance dans « Bonnes affaires ».");
}

async function runDiagnostic() {
  const cls = { OK: "ok", "!!": "warn", XX: "fail" };
  let r;
  try { r = await api("/api/diagnostic", { method: "POST", body: {} }); }
  catch (err) { toast(err.message); return; }
  const render = () => {
    const lines = r.lines.map((l) => `<div class="${cls[l.status] || ""}">${esc(l.text)}</div>`).join("");
    $("#dlg-title").textContent = r.done ? (r.ok ? "Connexion à Vinted : tout est prêt" : "Connexion à Vinted : problème détecté") : "Vérification en cours…";
    $("#dlg-body").innerHTML = `<div class="diag-lines">${lines || "<div class='muted'>Connexion à Vinted…</div>"}</div>`
      + (r.done ? "" : `<p class="muted small" style="margin-top:12px">Cela prend environ 15 secondes.</p>`)
      + (r.done && !r.ok ? `<p class="alert info" style="margin-top:12px">Envoie une capture de cette fenêtre et le fichier <code>${esc(r.file)}</code> (s'il existe) pour que l'agent soit adapté.</p>` : "");
  };
  const dialog = openDialog("Vérification en cours…", "", [{ label: "Fermer", primary: true }]);
  render();
  while (!r.done && $("#dlg").open) {
    await new Promise((ok) => setTimeout(ok, 1000));
    try { r = await api("/api/diagnostic"); }
    catch (err) { r = { ...r, done: true, ok: false, lines: [...r.lines, { status: "XX", text: err.message }] }; }
    if ($("#dlg").open) render();
  }
  await dialog;
}
$("#btn-diagnostic").addEventListener("click", runDiagnostic);

// --- bonnes affaires --------------------------------------------------------
async function loadDeals() {
  state.deals = await api(`/api/deals${state.dealFilter === "dismissed" ? "?tout=1" : ""}`);
  const select = $("#deal-niche");
  const niches = [...new Set(state.deals.map((d) => d.niche))].sort();
  select.innerHTML = `<option value="">Toutes les niches</option>${niches.map((n) => `<option ${n === state.dealNiche ? "selected" : ""}>${esc(n)}</option>`).join("")}`;
  renderDeals();
}

$$("#deal-filters .filter").forEach((b) => b.addEventListener("click", () => {
  const wasDismissed = state.dealFilter === "dismissed";
  state.dealFilter = b.dataset.f;
  $$("#deal-filters .filter").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  if (wasDismissed || state.dealFilter === "dismissed") loadDeals(); else renderDeals();
}));
$("#deal-niche").addEventListener("change", (e) => { state.dealNiche = e.target.value; renderDeals(); });

function renderDeals() {
  const el = $("#deals-content");
  const f = state.dealFilter;
  let deals = state.deals.filter((d) => (f === "dismissed" ? d.dismissed : !d.dismissed));
  if (f === "good") deals = deals.filter((d) => d.decision === "ACHETER" || d.decision === "NÉGOCIER");
  else if (f !== "dismissed") deals = deals.filter((d) => d.decision === f);
  if (state.dealNiche) deals = deals.filter((d) => d.niche === state.dealNiche);

  if (!deals.length) {
    const watched = state.settings ? state.settings.niches.filter((n) => n.affaires).length : null;
    el.innerHTML = `<div class="card empty">${watched === 0
      ? `<h3>Aucune niche surveillée</h3><p>Choisis les niches dans lesquelles chercher des annonces rentables : dans l'étude de marché (bouton « Surveiller les bonnes affaires ») ou dans les réglages.</p><button class="btn primary" id="go-settings">Choisir mes niches</button>`
      : `<h3>Rien pour l'instant</h3><p>Aucune annonce ne correspond à ce filtre. Active la surveillance ou lance une recherche : les annonces rentables apparaîtront ici.</p>`}</div>`;
    $("#go-settings")?.addEventListener("click", () => show("reglages"));
    return;
  }
  el.innerHTML = `<div class="grid">${deals.map(dealCard).join("")}</div>`;
  $$("[data-copy]", el).forEach((b) => b.addEventListener("click", async () => {
    const text = b.closest(".msg").querySelector("textarea").value;
    try { await navigator.clipboard.writeText(text); toast("Message copié"); }
    catch (_) { b.closest(".msg").querySelector("textarea").select(); toast("Sélectionné : copie-le avec Cmd+C"); }
  }));
  $$("[data-dismiss]", el).forEach((b) => b.addEventListener("click", async () => {
    const restore = state.dealFilter === "dismissed";
    await api(`/api/deals/${b.dataset.dismiss}/dismiss`, { method: "POST", body: { dismissed: !restore } });
    toast(restore ? "Annonce remise dans la liste" : "Annonce ignorée");
    loadDeals();
  }));
  $$("[data-bought]", el).forEach((b) => b.addEventListener("click", () => markBought(state.deals.find((d) => String(d.id) === b.dataset.bought))));
}

function dealCard(d) {
  const good = d.decision === "NÉGOCIER";
  const gain = good ? d.offer_profit : d.profit;
  const seller = d.seller?.rating != null ? `${nf1.format(d.seller.rating)}/5 (${d.seller.reviews ?? 0} avis)` : "non vérifié";
  return `<article class="card deal">
    <a class="photo" href="${esc(d.url)}" target="_blank" rel="noopener">
      ${d.photo_url ? `<img src="${esc(d.photo_url)}" alt="" loading="lazy">` : ""}
      <span class="badge ${BADGE[d.decision]}">${esc(d.decision)}</span><span class="score-pill">${d.score}/100</span>
    </a>
    <div class="body">
      <div><h3><a href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.title)}</a></h3>
        <div class="muted small">${[d.brand, d.size, d.condition].filter(Boolean).map(esc).join(" · ")} · ♥ ${d.favourites} · vendeur ${esc(seller)}</div>
        <div class="muted small">${esc(d.niche)} · repérée ${relTime(d.first_seen)}</div></div>
      <div class="highlight"><span>${good ? `Proposer <b>${eur(d.offer_price)}</b>` : d.decision === "ACHETER" ? "Acheter au prix affiché" : esc(d.reason)}</span><b class="${gain > 0 ? "positive" : ""}">${gain != null ? `+${eur(gain)}` : ""}</b></div>
      <div class="prices">
        <div><span>Prix affiché</span><b>${eur(d.price)}</b></div>
        <div><span>Revente</span><b>${eur(d.resale_price)}</b></div>
        <div><span>Coût total</span><b>${eur(d.total_cost)}</b></div>
        <div><span>Prix max</span><b>${eur(d.max_price)}</b></div>
      </div>
      ${d.flags?.length ? `<ul class="flags">${d.flags.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
      ${d.ai ? `<div class="ai-box"><b>Analyse IA</b> · contrefaçon : ${esc(d.ai.authenticity_risk)} · attrait ${esc(d.ai.resale_appeal)}/10<br>${esc(d.ai.verdict)}</div>` : ""}
      ${good ? `<div class="msg"><textarea readonly rows="3" aria-label="Message à envoyer">${esc(d.message)}</textarea><button class="btn small" data-copy>Copier le message</button></div>` : ""}
      <div class="actions">
        <a class="btn small primary" href="${esc(d.url)}" target="_blank" rel="noopener">Voir sur Vinted</a>
        <button class="btn small" data-bought="${d.id}">Je l'ai acheté</button>
        <button class="btn small ghost" data-dismiss="${d.id}">${d.dismissed ? "Remettre" : "Ignorer"}</button>
      </div>
    </div>
  </article>`;
}

async function markBought(d) {
  const r = await openDialog("Ajouter à mes achats", `
    <div class="form"><p class="muted" style="margin:0">${esc(d.title)}</p>
    <label class="field">Prix payé (€)<input type="number" step="0.01" min="0" name="price" value="${d.offer_price ?? d.price}" required></label>
    <p class="muted small" style="margin:0">Les frais (protection acheteurs, livraison, emballage) sont ajoutés automatiquement.</p></div>`,
    [{ label: "Annuler", value: "cancel" }, { label: "Ajouter", primary: true, submit: true, value: "ok" }]);
  if (r.action !== "ok") return;
  await api(`/api/deals/${d.id}/bought`, { method: "POST", body: { price: r.values.price } });
  toast("Ajouté à « Mes achats »");
  loadDeals(); loadStatus();
}

// --- achats -----------------------------------------------------------------
async function loadPurchases() {
  state.purchases = await api("/api/purchases");
  renderPurchases();
}

$$("#purchase-filters .filter").forEach((b) => b.addEventListener("click", () => {
  state.purchaseFilter = b.dataset.f;
  $$("#purchase-filters .filter").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  renderPurchases();
}));

function renderPurchases() {
  const { items, summary: s } = state.purchases;
  $("#purchase-kpis").innerHTML = `
    <div class="card kpi"><div class="label">Bénéfice réalisé</div><div class="value ${s.profit > 0 ? "positive" : s.profit < 0 ? "negative" : ""}">${eur(s.profit)}</div><div class="sub">${s.sold} vente(s) · rentabilité ${pct(s.roi)}</div></div>
    <div class="card kpi"><div class="label">Chiffre d'affaires</div><div class="value">${eur(s.revenue)}</div><div class="sub">sur ${s.count} achat(s)</div></div>
    <div class="card kpi"><div class="label">En stock</div><div class="value">${s.in_stock}</div><div class="sub">${eur(s.stock_value)} immobilisés</div></div>
    <div class="card kpi"><div class="label">Délai moyen de revente</div><div class="value">${s.avg_days_to_sell == null ? "–" : `${nf1.format(s.avg_days_to_sell)} j`}</div><div class="sub">de l'achat à la vente</div></div>`;
  const list = items.filter((p) => !state.purchaseFilter || p.status === state.purchaseFilter);
  const el = $("#purchases-content");
  if (!list.length) {
    el.innerHTML = `<div class="card empty"><h3>${items.length ? "Aucun article dans cette catégorie" : "Aucun achat pour l'instant"}</h3><p>Ajoute tes achats ici, ou clique sur « Je l'ai acheté » depuis une bonne affaire. Indique ensuite ton prix de vente pour suivre ton bénéfice réel.</p></div>`;
    return;
  }
  el.innerHTML = `<div class="purchase-list">${list.map((p) => `
    <div class="card purchase">
      ${p.photo_url ? `<img src="${esc(p.photo_url)}" alt="" loading="lazy">` : `<div class="ph"></div>`}
      <div style="min-width:0">
        <div style="font-weight:650">${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener" style="color:inherit">${esc(p.title)}</a>` : esc(p.title)}</div>
        <div class="muted small">${[p.niche, `acheté le ${new Date(p.buy_date).toLocaleDateString("fr-FR")}`].filter(Boolean).map(esc).join(" · ")}</div>
        <div class="row" style="margin-top:6px;gap:6px">
          <select class="input-sm" data-status="${p.id}" aria-label="Statut">${["en stock", "en vente", "vendu"].map((s) => `<option ${s === p.status ? "selected" : ""}>${s}</option>`).join("")}</select>
          <button class="btn small ghost" data-edit="${p.id}">Modifier</button>
        </div>
      </div>
      <div class="nums">
        <div class="small muted">Coût ${eur(p.total_cost)}</div>
        ${p.status === "vendu" ? `<div class="small muted">Vendu ${eur(p.sale_price)}</div><div style="font-weight:750" class="${p.profit >= 0 ? "positive" : "negative"}">${p.profit >= 0 ? "+" : ""}${eur(p.profit)}</div>`
          : `<div class="small muted">Objectif ${eur(p.target_price)}</div>`}
      </div>
    </div>`).join("")}</div>`;
  $$("[data-status]", el).forEach((sel) => sel.addEventListener("change", async () => {
    const p = items.find((x) => String(x.id) === sel.dataset.status);
    if (sel.value === "vendu" && p.sale_price == null) { sel.value = p.status; return editPurchase(p, "vendu"); }
    await api(`/api/purchases/${p.id}`, { method: "PUT", body: { status: sel.value } });
    loadPurchases();
  }));
  $$("[data-edit]", el).forEach((b) => b.addEventListener("click", () => editPurchase(items.find((x) => String(x.id) === b.dataset.edit))));
}

async function editPurchase(p = null, forceStatus = null) {
  const v = p || { title: "", buy_price: "", buy_costs: "", buy_date: new Date().toISOString().slice(0, 10), status: "en stock" };
  const status = forceStatus || v.status;
  const r = await openDialog(p ? (forceStatus === "vendu" ? "Article vendu" : "Modifier l'achat") : "Ajouter un achat", `
    <div class="form">
      <label class="field">Article<input type="text" name="title" value="${esc(v.title)}" required></label>
      <div class="form-grid">
        <label class="field">Prix d'achat (€)<input type="number" step="0.01" min="0" name="buy_price" value="${v.buy_price ?? ""}" required></label>
        <label class="field">Frais d'achat (€)<span class="hint">Protection, livraison, emballage.</span><input type="number" step="0.01" min="0" name="buy_costs" value="${v.buy_costs ?? ""}"></label>
        <label class="field">Date d'achat<input type="date" name="buy_date" value="${esc(v.buy_date)}"></label>
        <label class="field">Prix de revente visé (€)<input type="number" step="0.01" min="0" name="target_price" value="${v.target_price ?? ""}"></label>
        <label class="field">Statut<select name="status">${["en stock", "en vente", "vendu"].map((s) => `<option ${s === status ? "selected" : ""}>${s}</option>`).join("")}</select></label>
        <label class="field">Prix de vente (€)<input type="number" step="0.01" min="0" name="sale_price" value="${v.sale_price ?? ""}" ${forceStatus === "vendu" ? "autofocus required" : ""}></label>
        <label class="field">Frais de vente (€)<span class="hint">Boost, etc.</span><input type="number" step="0.01" min="0" name="sale_costs" value="${v.sale_costs ?? ""}"></label>
        <label class="field">Date de vente<input type="date" name="sale_date" value="${esc(v.sale_date ?? "")}"></label>
      </div>
      <label class="field">Notes<input type="text" name="notes" value="${esc(v.notes ?? "")}"></label>
    </div>`,
    [...(p ? [{ label: "Supprimer", danger: true, value: "delete" }] : []), { label: "Annuler", value: "cancel" }, { label: "Enregistrer", primary: true, submit: true, value: "ok", validate: () => $("#dlg-form").reportValidity() }]);
  if (r.action === "delete") {
    await api(`/api/purchases/${p.id}`, { method: "DELETE" });
    toast("Achat supprimé");
  } else if (r.action === "ok") {
    const body = { ...r.values };
    if (!body.sale_costs) body.sale_costs = 0;
    if (!body.buy_costs) body.buy_costs = 0;
    await (p ? api(`/api/purchases/${p.id}`, { method: "PUT", body }) : api("/api/purchases", { method: "POST", body }));
    toast("Enregistré");
  } else return;
  loadPurchases(); loadStatus();
}
$("#btn-add-purchase").addEventListener("click", () => editPurchase());

// --- réglages ---------------------------------------------------------------
async function loadSettings() {
  state.settings = await api("/api/settings");
  renderNiches();
  const form = $("#settings-form");
  $$("[name]", form).forEach((input) => {
    if (!input.name.includes(".")) return;
    const [section, key] = input.name.split(".");
    let value = state.settings[section]?.[key];
    if (input.type === "checkbox") input.checked = !!value;
    else input.value = value == null ? "" : input.hasAttribute("data-percent") ? Math.round(value * 1000) / 10 : value;
  });
  checkUpdate();
  $("#ai-key-hint").textContent = state.settings.ai_key_set ? "Une clé est enregistrée sur ce Mac. Laisse vide pour la garder." : "Enregistrée uniquement sur ce Mac.";
  if (state.status?.local) {
    $("#phone-card").classList.remove("hidden");
    if (state.status.phone_url) {
      $("#phone-url").textContent = state.status.phone_url;
      $("#phone-qr").innerHTML = `<img src="/api/phone-qr.svg" alt="QR code d'accès depuis le téléphone" width="164" height="164">`;
    } else {
      $("#phone-qr").innerHTML = `<span class="muted small">Pas de Wi-Fi détecté</span>`;
    }
  } else {
    $("#phone-card").classList.add("hidden");
    $("#btn-quit").closest(".card").classList.add("hidden");
  }
}

function renderNiches() {
  const el = $("#niches-list");
  const niches = state.settings.niches;
  if (!niches.length) { el.innerHTML = `<p class="muted">Aucune niche. Ajoute-en une pour commencer.</p>`; return; }
  el.innerHTML = niches.map((n, i) => `
    <div class="niche-row">
      <div style="min-width:0"><div style="font-weight:650">${esc(n.name)}</div>
        <div class="muted small">« ${esc(n.search_text)} »${n.price_to ? ` · budget max ${eur(n.price_to)}` : ""}${n.resale_price ? ` · revente ${eur(n.resale_price)}` : ""}${n.min_profit ? ` · bénéfice min ${eur(n.min_profit)}` : ""}</div></div>
      <div class="toggles row">
        <label class="switch"><input type="checkbox" data-flag="etude" data-i="${i}" ${n.etude ? "checked" : ""}> Étude</label>
        <label class="switch"><input type="checkbox" data-flag="affaires" data-i="${i}" ${n.affaires ? "checked" : ""}> Affaires</label>
      </div>
      <button class="btn small ghost" data-edit-niche="${i}">Modifier</button>
    </div>`).join("");
  $$("[data-flag]", el).forEach((c) => c.addEventListener("change", async () => {
    const niches = state.settings.niches.map((n) => ({ ...n }));
    niches[+c.dataset.i][c.dataset.flag] = c.checked;
    await saveNiches(niches);
    toast(c.checked ? "Activé" : "Désactivé");
  }));
  $$("[data-edit-niche]", el).forEach((b) => b.addEventListener("click", () => editNiche(state.settings.niches[+b.dataset.editNiche])));
}

async function saveNiches(niches) {
  try {
    state.settings = await api("/api/settings", { method: "PUT", body: { niches } });
    renderNiches();
    return true;
  } catch (err) { toast(err.message); return false; }
}

async function editNiche(niche = null, title = null) {
  const settings = state.settings || await api("/api/settings");
  state.settings = settings;
  const original = niche ? settings.niches.find((n) => n.name === niche.name) : null;
  const v = niche || { name: "", search_text: "", etude: true, affaires: false };
  const ids = (x) => (Array.isArray(x) ? x.join(", ") : x ?? "");
  const r = await openDialog(title || (original ? "Modifier la niche" : "Nouvelle niche"), `
    <div class="form">
      <div class="form-grid">
        <label class="field">Nom<input type="text" name="name" value="${esc(v.name)}" required placeholder="Ex. Vestes Carhartt"></label>
        <label class="field">Mots-clés de recherche Vinted<input type="text" name="search_text" value="${esc(v.search_text)}" required placeholder="Ex. veste carhartt"></label>
      </div>
      <div class="row" style="gap:18px">
        <label class="switch"><input type="checkbox" name="etude" ${v.etude ? "checked" : ""}> Inclure dans l'étude de marché</label>
        <label class="switch"><input type="checkbox" name="affaires" ${v.affaires ? "checked" : ""}> Chercher les bonnes affaires</label>
      </div>
      <div class="form-grid">
        <label class="field">Prix minimum (€)<span class="hint">Écarte les annonces trop bon marché (accessoires…).</span><input type="number" step="1" min="0" name="price_from" value="${v.price_from ?? ""}"></label>
        <label class="field">Budget d'achat max (€)<span class="hint">Bonnes affaires uniquement.</span><input type="number" step="1" min="0" name="price_to" value="${v.price_to ?? ""}"></label>
        <label class="field">Prix de revente connu (€)<span class="hint">Si tu sais à combien tu revends. Sinon, estimé automatiquement.</span><input type="number" step="0.5" min="0" name="resale_price" value="${v.resale_price ?? ""}"></label>
        <label class="field">Bénéfice minimum (€)<span class="hint">Vide = réglage général.</span><input type="number" step="0.5" min="0" name="min_profit" value="${v.min_profit ?? ""}"></label>
        <label class="field">Livraison à l'achat (€)<span class="hint">Vide = réglage général.</span><input type="number" step="0.1" min="0" name="inbound_shipping" value="${v.inbound_shipping ?? ""}"></label>
      </div>
      <details><summary class="muted small" style="cursor:pointer">Filtres avancés (identifiants Vinted)</summary>
        <p class="muted small">Ces numéros apparaissent dans l'adresse d'une recherche filtrée sur le site Vinted (ex. <code>brand_ids[]=255</code>). Sépare-les par des virgules.</p>
        <div class="form-grid">
          <label class="field">Marques<input type="text" name="brand_ids" value="${esc(ids(v.brand_ids))}"></label>
          <label class="field">Tailles<input type="text" name="size_ids" value="${esc(ids(v.size_ids))}"></label>
          <label class="field">Catégories<input type="text" name="catalog_ids" value="${esc(ids(v.catalog_ids))}"></label>
          <label class="field">États<span class="hint">6 neuf avec étiquette, 1 neuf sans, 2 très bon…</span><input type="text" name="status_ids" value="${esc(ids(v.status_ids))}"></label>
        </div>
      </details>
    </div>`,
    [...(original ? [{ label: "Supprimer", danger: true, value: "delete" }] : []), { label: "Annuler", value: "cancel" }, { label: "Enregistrer", primary: true, submit: true, value: "ok", validate: () => $("#dlg-form").reportValidity() }]);
  let niches = settings.niches.map((n) => ({ ...n }));
  if (r.action === "delete") {
    if (!confirm(`Supprimer la niche « ${original.name} » ? Les données déjà collectées sont conservées.`)) return false;
    niches = niches.filter((n) => n.name !== original.name);
  } else if (r.action === "ok") {
    const updated = { ...r.values };
    if (original) niches = niches.map((n) => (n.name === original.name ? updated : n));
    else {
      if (niches.some((n) => n.name === updated.name)) { toast("Une niche porte déjà ce nom"); return false; }
      niches.push(updated);
    }
  } else return false;
  const ok = await saveNiches(niches);
  if (ok) toast("Niches enregistrées");
  return ok;
}
$("#btn-add-niche").addEventListener("click", () => editNiche());

$("#settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {};
  $$("[name]", e.target).forEach((input) => {
    if (input.name === "ai_key") { if (input.value.trim()) body.ai_key = input.value.trim(); return; }
    const [section, key] = input.name.split(".");
    body[section] = body[section] || {};
    if (input.type === "checkbox") body[section][key] = input.checked;
    else if (input.type === "number") {
      if (input.value === "") return;
      const n = parseFloat(input.value);
      body[section][key] = input.hasAttribute("data-percent") ? n / 100 : n;
    } else body[section][key] = input.value.trim();
  });
  try {
    state.settings = await api("/api/settings", { method: "PUT", body });
    $("[name=ai_key]").value = "";
    toast("Réglages enregistrés");
    loadSettings();
  } catch (err) { toast(err.message); }
});

$("#btn-quit").addEventListener("click", async () => {
  if (!confirm("Quitter l'agent ? La collecte s'arrêtera jusqu'au prochain lancement.")) return;
  await api("/api/quit", { method: "POST" }).catch(() => {});
  document.body.innerHTML = `<main><div class="card empty" style="margin-top:40px"><h3>L'agent est fermé</h3><p>Relance l'app « Agent Vinted » pour le rouvrir. Tu peux fermer cet onglet.</p></div></main>`;
});

// --- mises à jour -------------------------------------------------------------
async function checkUpdate(force = false) {
  let info;
  try { info = await api(`/api/update${force ? "?force=1" : ""}`); } catch (_) { return null; }
  const banner = $("#update-banner");
  banner.classList.toggle("hidden", !info.available);
  $("#update-title").textContent = info.available && info.latest?.title ? `Nouveautés : ${info.latest.title}` : "";
  const status = $("#update-status");
  if (status) {
    const current = info.dev ? "copie de développement" : (info.current_short || "inconnue");
    status.textContent = `Version installée : ${current}. ` + (info.error ? info.error
      : info.available ? "Une nouvelle version est disponible." : "L'agent est à jour.");
  }
  return info;
}

async function runUpdate() {
  let state;
  try { state = await api("/api/update", { method: "POST" }); } catch (err) { toast(err.message); return; }
  const dialog = openDialog("Mise à jour", `<p id="update-msg">${esc(state.message)}</p>
    <p class="muted small">Tes niches, réglages, données d'étude et achats sont conservés. Ne ferme pas cette page.</p>`, [{ label: "Fermer" }]);
  for (;;) {
    await new Promise((ok) => setTimeout(ok, 1500));
    try { state = await api("/api/update/state"); } catch (_) { state = { status: "restarting", message: "Redémarrage de l'agent…" }; }
    const msg = $("#update-msg");
    if (msg) msg.textContent = state.message;
    if (state.status === "error") { await dialog; return; }
    if (state.status === "restarting") break;
  }
  // L'agent redémarre avec la nouvelle version : on attend qu'il réponde, puis on recharge la page.
  await new Promise((ok) => setTimeout(ok, 2500));
  for (let i = 0; i < 120; i++) {
    try {
      const r = await fetch("/api/status", { cache: "no-store" });
      if (r.ok) { location.reload(); return; }
    } catch (_) { /* pas encore relancé */ }
    await new Promise((ok) => setTimeout(ok, 1000));
  }
  const msg = $("#update-msg");
  if (msg) msg.textContent = "L'agent ne répond pas après la mise à jour. Relance l'app « Agent Vinted ».";
}
$("#btn-update").addEventListener("click", runUpdate);
$("#btn-check-update").addEventListener("click", async () => {
  const b = $("#btn-check-update");
  b.disabled = true;
  const info = await checkUpdate(true);
  b.disabled = false;
  if (info?.available) runUpdate(); else if (info && !info.error) toast("L'agent est à jour");
});

// --- démarrage --------------------------------------------------------------
(async function init() {
  let start = "etude";
  try { start = localStorage.getItem("vue") || start; } catch (_) { /* rien */ }
  await loadStatus();
  api("/api/settings").then((s) => { state.settings = s; }).catch(() => {});
  show(["etude", "affaires", "achats", "reglages"].includes(start) ? start : "etude");
  setInterval(loadStatus, 5000);
  checkUpdate();
  setInterval(() => checkUpdate(), 3600 * 1000);
  setInterval(() => { if (!$("#dlg").open && state.view !== "reglages") refreshView(); }, 20000);
})();
