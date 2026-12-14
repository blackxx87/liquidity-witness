"use strict";
const $ = (id) => document.getElementById(id);
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const usd = (n) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 0,
    maximumFractionDigits:
      Number(n) > 0 && Number(n) < 0.01
        ? 9
        : Number(n) > 0 && Number(n) < 1
          ? 4
          : 0,
  }).format(n);
const number = (n) =>
  new Intl.NumberFormat("en-US", { maximumFractionDigits: 5 }).format(n);
const date = (t) =>
  new Intl.DateTimeFormat("en-GB", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
    timeZone: "UTC",
  }).format(new Date(t)) + " UTC";
const link = (url, label) =>
  /^(https:\/\/|\/evidence\/)/.test(url)
    ? '<a href="' +
      esc(url) +
      '" target="_blank" rel="noopener noreferrer">' +
      esc(label) +
      "</a>"
    : esc(label);
const liveCredit = link("https://www.coingecko.com/en/api/", "Powered by CoinGecko API");
const exampleWatchPool = "3QEjh8vMM5ohiKvoZ4zTuk3XXxxGT6dGYRwznktzENuM";
const amount = (value, decimals = 9) => number(Number(value) / 10 ** decimals);
const metric = (val, label) =>
  '<div class="metric"><b>' + esc(val) + "</b>" + esc(label) + "</div>";
const label = (code) =>
  ({
    accept: "Accept receipt",
    open: "Keep alert open",
    quiet: "Below threshold",
  })[code] || code;
let lab, current, lastLive;
const config = () => ({
  rule: $("rule").value,
  drop: Number($("drop").value),
  material: Number($("material").value),
  floor: Number($("floor").value),
  checks: Array.from(
    $("custom-checks").querySelectorAll("input:checked"),
    (x) => x.value,
  ),
});
async function api(path, data) {
  const options =
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        };
  const res = await fetch(path, options);
  const value = await res.json();
  if (!res.ok) {
    const error = new Error(value.error || "The request failed");
    error.retryAfter = Number(res.headers.get("Retry-After")) || 0;
    throw error;
  }
  return value;
}
function navigate() {
  const sections = ["investigate", "alert", "lab", "watch", "inspect"];
  const hash = location.hash.slice(1);
  const id = sections.includes(hash) ? hash : "investigate";
  for (const name of sections) $(name).hidden = name !== id;
  for (const tab of document.querySelectorAll('nav[aria-label="Workspace"] a')) {
    if (tab.hash === "#" + id) tab.setAttribute("aria-current", "page");
    else if (id === "alert" && tab.hash === "#investigate") tab.setAttribute("aria-current", "location");
    else tab.removeAttribute("aria-current");
  }
}
$("rule").addEventListener("change", () => {
  $("custom-checks").hidden = $("rule").value !== "custom";
});
window.addEventListener("hashchange", navigate);
navigate();
function status(id, msg, error = false) {
  const e = $(id);
  e.textContent = msg;
  e.classList.toggle("error", error);
}
async function task(button, statusId, fn) {
  button.disabled = true;
  status(statusId, "Checking evidence…");
  try {
    await fn();
    status(statusId, "");
  } catch (e) {
    status(statusId, e.message, true);
  } finally {
    button.disabled = false;
  }
}
function preview() {
  const r = lab.rows.find((x) => x.id === "late-receipt"),
    [a, b] = r.case.samples;
  $("incident-name").textContent = r.case.name + " / SOL";
  $("preview-values").innerHTML =
    '<div class="pair"><div><small>First observation</small><strong>' +
    usd(a.usd) +
    '</strong><i class="tracebar"></i></div><div><small>Later observation</small><strong>' +
    usd(b.usd) +
    '</strong><i class="tracebar short"></i></div></div>';
  $("preview-note").textContent =
    "Synthetic USD reserves · finalized Solana receipt";
}
function evidenceHtml(row, cfg) {
  const c = row.case,
    r = row.receipt,
    signal = row.outcomes.proof.signal;
  let timeline = "";
  if (c.kind === "market") {
    const [a, b] = c.samples;
    timeline =
      '<div class="stack"><div class="step"><b>Pool opening receipt</b><p>' +
      date(r.t) +
      "</p></div>" +
      [a, b]
        .map(
          (s, i) =>
            '<div class="step"><b>' +
            (i ? "Later" : "First") +
            " reserve observation · " +
            usd(s.usd) +
            "</b><p>" +
            date(s.t) +
            " · SOL benchmark $" +
            number(s.sol.usd) +
            '</p><div class="source">' +
            "Synthetic reserve and SOL price" +
            "</div></div>",
        )
        .join("") +
      "</div>" +
      '<p class="source">' + esc(adjustedReserveMove(signal, cfg)) +
      ". Any cause requires separate evidence.</p>" + reserveThresholdSummary(signal, cfg);
  } else if (c.kind === "curve") {
    timeline =
      '<div class="metrics">' +
      metric(number(signal.before_sol), "SOL on curve before") +
      metric(number(signal.after_sol), "SOL on curve after") +
      metric(usd(signal.size), "Scenario value of decrease") +
      '</div><p class="source">Benchmark $' +
      number(c.price.usd) +
      " per SOL · " +
      date(c.price.t) +
      " · " +
      "Synthetic SOL price" +
      "</p>";
  }
  return (
    timeline +
    chainHtml(r, true) +
    '<p class="source">Reference assessment · ' +
    esc(c.reference.note) +
    "</p>"
  );
}
function chainHtml(r, local) {
  const q = r.quote,
    b = r.base;
  let out =
    '<div class="step receipt"><b>' +
    esc(r.reason) +
    "</b><p>" +
    date(r.t) +
    " · slot " +
    esc(r.slot) +
    '</p><p class="source">' +
    link("https://solscan.io/tx/" + r.signature, "Open transaction") +
    (local
      ? " · " + link("/evidence/" + r.signature, "Captured RPC JSON")
      : "") +
    "</p></div>";
  if (r.withdrawn)
    out +=
      '<div class="stack">' +
      r.withdrawn
        .map(
          (v) =>
            '<div class="step"><b>' +
            amount(v.amount, v.decimals) +
            " " +
            (v.mint === "So11111111111111111111111111111111111111112"
              ? "wrapped SOL"
              : "token units") +
            ' withdrawn</b><p class="source">' +
            link("https://solscan.io/account/" + v.vault, "Pool vault") +
            " → " +
            link(
              "https://solscan.io/account/" + v.recipient,
              "Recipient token account",
            ) +
            "</p></div>",
        )
        .join("") +
      "</div>";
  if (q)
    out +=
      '<div class="metrics">' +
      metric(amount(q.initial), "SOL initially deposited") +
      metric(amount(q.lower), "SOL guaranteed to remain") +
      metric(amount(q.ending), "SOL in vault at finality") +
      "</div>" +
      '<p class="source">Possible retained opening funds: ' +
      amount(q.lower) +
      "–" +
      amount(q.upper) +
      " SOL. Later deposits can increase the ending balance.</p>";
  if (b)
    out +=
      '<p class="source">Base asset · ' +
      amount(b.initial, b.decimals) +
      " units deposited · " +
      (b.from_curve
        ? "matched from the bonding curve through its staging account"
        : "origin not fully attributable") +
      "</p>";
  return out;
}
function outcomeBox(head, o) {
  return (
    '<div><span class="label">' +
    esc(head) +
    '</span><h3 class="' +
    (o.decision === "open" ? "badgeopen" : "badgeaccept") +
    '">' +
    esc(label(o.decision)) +
    "</h3><p>" +
    esc(o.reason) +
    "</p>" +
    (o.correct === false
      ? '<p class="warning"><strong>Disagrees with the reference assessment</strong></p>'
      : "") +
    "</div>"
  );
}
function caseHeading(c) {
  return {
    market: "Market reserve alert",
    curve: "Curve reserve alert",
    opening: "Opening receipt review",
  }[c.kind];
}
function renderLab() {
  const cfg = lab.config,
    selected = lab.selected;
  const a = lab.holdout[cfg.rule],
    b = lab.holdout[selected];
  const row = lab.rows.find((r) => r.id === current) || lab.rows[0];
  const c = row.case;
  const choices = lab.rows
    .map(
      (x) =>
        '<option value="' +
        esc(x.id) +
        '" ' +
        (x.id === row.id ? "selected" : "") +
        ">" +
        esc(x.case.name + " · " + caseHeading(x.case)) +
        "</option>",
    )
    .join("");
  const checkLabels = {
    identity: "pool identity",
    window: "event timing",
    origin: "source attribution",
    coverage: "retained SOL coverage",
  };
  const compare =
    "Fitted conditions: " +
    lab.search.checks.map((k) => checkLabels[k]).join(", ");
  const message =
    current !== lab.focus
      ? "Case analysis"
      : lab.counterexample
        ? "A counterexample was found"
        : "No counterexample on the active discovery cases";
  $("lab-results").innerHTML =
    '<article class="panel"><div class="focushead"><p class="kicker">' +
    esc(message) +
    "</p><h2>Review the decision</h2></div>" +
    '<label class="case-select">Explore another case<select id="case-pick">' +
    choices +
    "</select></label>" +
    '<p><span class="tag">' +
    esc(c.split === "holdout" ? "Held-out case" : "Discovery case") +
    "</span> " +
    "Finalized Solana receipt · " +
    esc(caseHeading(c)) +
    " · " +
    esc(c.name) +
    (c.kind === "opening" ? "" : " · Synthetic market inputs") +
    "</p>" +
    '<div class="decisiongrid">' +
    outcomeBox("Your rule", row.outcomes[cfg.rule]) +
    outcomeBox("Proposed rule", row.outcomes[selected]) +
    "</div>" +
    '<p class="hint">' +
    esc(compare) +
    '</p><details class="fold"><summary>Inspect the evidence and timeline</summary>' +
    evidenceHtml(row, cfg) +
    "</details></article>" +
    '<article class="panel"><p class="kicker">Validation · separate token mints</p><h2>What changes on held-out cases?</h2>' +
    '<div class="metrics">' +
    metric(a.false_clear + " → " + b.false_clear, "Incorrect clearances") +
    metric(
      a.unnecessary_open + " → " + b.unnecessary_open,
      "Unnecessary open alerts",
    ) +
    metric(b.tested + " / " + (b.tested + b.quiet), "Cases evaluated") +
    "</div>" +
    '<p class="hint">' +
    b.valid_open +
    " reference cases should stay open and " +
    b.valid_accept +
    " may clear at your settings. " +
    b.quiet +
    " below threshold. On these " + (b.tested + b.quiet) + " held-out cases the proposed rule produced " +
    (a.false_clear === b.false_clear ? "the same number of incorrect clearances" : Math.abs(a.false_clear - b.false_clear) + (a.false_clear > b.false_clear ? " fewer" : " more") + " incorrect clearances") +
    ". Both policies cleared " +
    lab.same_receipt +
    " eligible held-out cases on the same finalized receipt (zero additional blockchain slots for those cases). This is a selected case study; it does not estimate market-wide accuracy.</p>" +
    '<details class="fold"><summary>How the agent selected a rule</summary><p>The agent searches all 16 combinations of four conditions on five discovery cases and three labelled counterfactual controls (wrong pool, old receipt and unproven source). It minimizes incorrect clearances, then unnecessary open alerts, then the number of conditions. The fitted rule is frozen before validation on different mints.</p>' +
    '<div class="tablebox"><table><thead><tr><th>Discovery policy</th><th>Incorrect clearances</th><th>Unnecessary open</th></tr></thead><tbody>' +
    Object.entries(lab.discovery)
      .map(
        ([k, v]) =>
          "<tr><td>" +
          esc(lab.rules[k]) +
          "</td><td>" +
          v.false_clear +
          "</td><td>" +
          v.unnecessary_open +
          "</td></tr>",
      )
      .join("") +
    "</tbody></table></div></details>" +
    '<div class="actions"><button id="download">Download decision report</button><a href="#inspect">Inspect your own receipt</a><a id="field-evidence" href="#watch">Trace a captured withdrawal</a></div></article>';
  $("case-pick").addEventListener("change", (e) => {
    current = e.target.value;
    renderLab();
    $("case-pick").focus();
  });
  $("field-evidence").onclick = () => {
    $("field-case").value = "rpow";
    $("field-run").click();
  };
  $("download").addEventListener("click", () =>
    download({
      market_inputs: "Synthetic scenario",
      transaction_source: "Finalized Solana RPC",
      generated: new Date().toISOString(),
      config: cfg,
      selected,
      search: lab.search,
      discovery: lab.discovery,
      holdout: lab.holdout,
      case: row,
    }),
  );
  $("lab-results").hidden = false;
}
function download(obj, filename = "liquidity-witness-report.json") {
  saveBlob(new Blob([JSON.stringify(obj, null, 2)], { type: "application/json" }), filename);
}
function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$("lab-form").addEventListener("submit", (e) => {
  e.preventDefault();
  task(e.submitter, "lab-status", async () => {
    lab = await api("/api/lab", config());
    current = lab.focus;
    renderLab();
    $("lab-results").scrollIntoView({ block: "start" });
    $("case-pick").focus({ preventScroll: true });
  });
});
$("example-sig").onclick = () => {
  $("sig").value = lab.rows.find(
    (r) => r.id === "opening-debit",
  ).case.signature;
  $("sig").focus();
};
$("example-pool").onclick = () => {
  $("pool-id").value = exampleWatchPool;
  $("pool-id").focus();
};
$("open-proof").onclick = (event) => {
  event.preventDefault();
  location.hash = "inspect";
  navigate();
  const button = $("proof-form").querySelector("button");
  if (!button.disabled) button.click();
};
$("proof-form").onsubmit = (event) => {
  event.preventDefault();
  task(event.submitter, "proof-status", async () => {
    const panel = $("proof-result");
    panel.replaceChildren();
    const r = await api("/api/withdrawal", { config: { material: Number($("proof-floor").value) } });
    const price = r.benchmark;
    panel.innerHTML = "<h3>" + esc(r.decision) + '</h3><div class="metrics">' +
      metric(r.units, "Wrapped SOL withdrawn") + metric(r.ending, "SOL left in the vault") + "</div><p>" +
      link("https://explorer.solana.com/tx/" + r.signature, r.source) + " · " + date(r.t) + "</p>" +
      (price ? "<p>Estimated transfer value " + scanMoney.format(r.value) + " using the " + date(price.t) + " hourly SOL/USD observation · " + liveCredit + "</p>" +
        valuationCard(price, r.units, r.value, r.t, r.threshold) : "") +
      "<p>Review threshold " + usd(r.threshold) + ". The valuation covers the wrapped SOL transfer only.</p>" +
      r.warnings.map(w => '<p class="warning">' + esc(w) + "</p>").join("") +
      '<button type="button" id="save-proof">Save this decision</button>';
    $("save-proof").onclick = () => saveDecision({
      pool: r.pool, source: r.source, finding: "Verified withdrawal transfer", priority: r.decision,
      threshold: r.threshold, recorded_at: r.recorded_at, coverage: {}, benchmark: price, usd: r.value,
      selected: {signature: r.signature, t: r.t, slot: r.slot, debit: r.units}, warnings: r.warnings,
    });
    panel.focus();
  });
};
$("tx-form").onsubmit = (e) => {
  e.preventDefault();
  task(e.submitter, "inspect-status", async () => {
    $("inspect-results").replaceChildren();
    const data = await api("/api/transaction", {
      signature: $("sig").value.trim(),
      config: config(),
    });
    $("inspect-results").innerHTML =
      '<article class="panel"><p class="kicker">Finalized transaction</p><h2>' +
      esc(label(data.finding[0])) +
      "</h2><p>" +
      esc(data.finding[1]) +
      '</p><p class="hint">Your configured rule: ' +
      esc(label(data.comparison[0])) +
      " · verified coverage floor " +
      esc(data.coverage_floor) +
      "%</p>" +
      chainHtml(data.receipt, false) +
      (data.market
        ? "<p>Current market · " +
          link(poolPage(data.market.pool), data.market.name) +
          " · " +
          usd(data.market.usd) +
          " reserves</p>"
        : "") +
      (data.benchmark
        ? '<p class="source">Current SOL · $' +
          number(data.benchmark.usd) +
          " · " +
          date(data.benchmark.t) +
          "</p>"
        : "") +
      ((data.market || data.benchmark) ? '<p class="source">' + liveCredit + "</p>" : "") +
      marketCard(data.market, data.benchmark) + data.warnings
        .map((v) => '<p class="warning">' + esc(v) + "</p>")
        .join("") +
      "</article>";
  });
};
function focusWatchResults(result = $("watch-results")) {
  result.focus({ preventScroll: true });
  result.scrollIntoView({ block: "start" });
}
function windowHtml(w, replay) {
  const seconds = Math.abs(w.offset_seconds);
  const timing = {
    inside: seconds + " seconds after the first reading · inside the window",
    before: seconds + " seconds before the first reading · outside the window",
    at_start: "At the first reading · outside the window",
    after: seconds + " seconds after the last reading · outside the window",
    unresolved: "No verified transaction for this window",
  };
  return '<div class="step"><b>' + esc(timing[w.timing]) + '</b><p>' +
    date(w.start) + ' → ' + date(w.end) + ' (' + esc(w.duration) + ' s)</p>' +
    (w.before_usd != null && w.after_usd != null ? '<p>' + (replay ? 'Synthetic reserves ' : 'Pool reserves ') + usd(w.before_usd) + ' → ' + usd(w.after_usd) + (replay ? '' : ' · ' + liveCredit) + '</p>' : '') +
    '<p>' + esc(w.reason) + '</p><p class="hint">' +
    (w.examined != null ? esc(w.examined) + (w.examined === 1 ? ' transaction inspected' : ' transactions inspected') + ' · ' : '') +
    esc(w.attempts) + (w.attempts === 1 ? ' search' : ' searches') + (replay ? ' in this replay' : '') +
    (w.partial ? ' · Source coverage is partial' : '') + '</p>' +
    (w.audit ? '<p class="source">Finalized activity · ' + w.audit.transactions.map((sig, i) =>
      link("https://explorer.solana.com/tx/" + sig, "Swap receipt " + (i + 1))).join(" · ") + '</p>' : '') + '</div>';
}
function episodesHtml(episodes, showReceipt = true) {
  return (episodes || []).map(e => {
    const n = e.windows.length;
    return '<article class="panel episode"><p class="kicker">' + esc(e.name) + ' · ' +
      (e.receipt ? '1 verified transaction' : 'Unresolved alert') + ' · ' + n +
      (n === 1 ? ' observation window' : ' observation windows') +
      (showReceipt ? '' : ' · Synthetic market inputs') +
      '</p><h2>' + esc(e.headline) + '</h2><p>' + esc(e.detail) + '</p>' +
      '<details class="fold"><summary>' + (n === 1 ? 'Inspect observation window' : 'Compare ' + n + ' observation windows') +
      '</summary>' + e.windows.map(w => windowHtml(w, !showReceipt)).join('') + '</details>' +
      (showReceipt && e.receipt ? '<details class="fold"><summary>Inspect finalized transaction</summary>' +
        chainHtml(e.receipt, false) + '</details>' : '') + '</article>';
  }).join('');
}
function reserveMagnitude(rounded, result, limit, money = false) {
  const format = money ? (value) => scanMoney.format(value) : (value) => number(value) + "%";
  if (!result || (rounded >= limit) === result.met) return format(Math.abs(rounded));

  // Use the backend's decimal text so converting to a float cannot round it back to the threshold.
  const exact = /^-?(\d+)(?:\.(\d{1,8}))?$/.exec(result.value);
  if (!exact) return "less than " + format(limit || 0.01);
  const integer = exact[1].replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const value = exact[2] ? integer + "." + exact[2] : integer;
  return money ? "$" + value : value + "%";
}
function adjustedReserveMove(signal, cfg) {
  if (signal.pct === null || signal.size === null) return "SOL-adjusted reserve change is not calculable from a zero-reserve baseline.";
  const thresholds = signal.threshold_results;
  const material = thresholds?.material;
  const boundaryDisagreement = material && (signal.size >= cfg.material) !== material.met;
  if (!signal.pct && !signal.size && !boundaryDisagreement) return "No SOL-adjusted movement at the displayed precision";
  const direction = signal.pct < 0 || signal.size < 0 || material?.value.startsWith("-") ? "increase" : "decline";
  return "Adjusted reserve " + direction + ": " + reserveMagnitude(signal.pct, thresholds?.drop, cfg.drop) +
    " · " + reserveMagnitude(signal.size, material, cfg.material, true);
}
function reserveThresholdSummary(signal, cfg) {
  const limits = "Rule: at least " + esc(cfg.drop) + "% and " + usd(cfg.material);
  const checks = signal.threshold_results;
  if (!checks) return '<p class="hint">' + limits + '</p>';
  const statusText = (check) => check.met ? "reached" : "below threshold";
  return '<p class="hint">' + limits + '<br>' +
    'Reserve drop: <strong>' + statusText(checks.drop) + '</strong> · USD amount: <strong>' +
    statusText(checks.material) + '</strong></p>';
}
function liveMarketImpact(signal, cfg) {
  if (!signal?.before || !signal?.after) return "";
  const a = signal.before;
  const b = signal.after;
  const poolSource = (b.url || "").includes("api.coingecko.com")
    ? "CoinGecko Onchain API"
    : (b.url || "").includes("api.geckoterminal.com")
      ? "GeckoTerminal by CoinGecko"
      : "CoinGecko market data";
  const reserveSource = b.url ? link(b.url, poolSource) : esc(poolSource);
  const priceSource = b.sol.url
    ? link(b.sol.url, b.sol.url.includes("/simple/price") ? "CoinGecko Simple Price" : "CoinGecko price source")
    : liveCredit;
  const adjusted = adjustedReserveMove(signal, cfg);
  const raw = signal.raw_pct
    ? "Raw reserve " + (signal.raw_pct < 0 ? "increase" : "decline") + ": " +
      number(Math.abs(signal.raw_pct)) + "% in USD"
    : "Raw USD reserve change: 0%";
  return '<div class="scan-policy market-impact"><p class="kicker">Live CoinGecko evidence</p>' +
    '<p><b>Pool reserves</b> · ' + reserveSource + ' · ' + scanMoney.format(a.usd) + ' at ' +
      date(a.pool_read_at || a.t) + ' → ' + scanMoney.format(b.usd) + ' at ' +
      date(b.pool_read_at || b.t) + '</p>' +
    '<p><b>CoinGecko SOL/USD</b> · ' + priceSource + ' · ' + scanMoney.format(a.sol.usd) + ' at ' +
      date(a.sol.t) + ' → ' + scanMoney.format(b.sol.usd) + ' at ' + date(b.sol.t) + '</p>' +
    '<p>' + raw + ' · ' + esc(adjusted) + '</p>' +
    reserveThresholdSummary(signal, cfg) +
    '<p class="hint">' + (signal.active ? 'The agent opened a review.' : 'No review was opened.') + '</p>' +
    '<details class="fold"><summary>Check the calculation</summary>' +
    '<p>Adjusted move = (start reserves ÷ start SOL/USD − end reserves ÷ end SOL/USD) × end SOL/USD.</p>' +
    '<p>Raw inputs: (' + esc(a.usd) + ' ÷ ' + esc(a.sol.usd) + ' − ' +
      esc(b.usd) + ' ÷ ' + esc(b.sol.usd) + ') × ' + esc(b.sol.usd) + '</p></details>' +
    '<p class="source">' +
      link(poolPage(b.pool), 'Public pool page') + ' · ' + liveCredit + '</p></div>';
}
function investigationHtml(result) {
  const scan = result.investigation;
  if (!scan) return "";
  const receipts = (scan.receipts || []).map(r => chainHtml(r,false)).join("");
  const replayCount = (result.previous_investigations || []).length;
  return '<div class="step"><b>Autonomous investigation</b><p>' +
    esc(scan.receipts_examined || 0) + ' transactions inspected · ' + esc(scan.calls) + ' source requests' +
    (scan.retries ? ' · ' + esc(scan.retries) + ' automatic retries' : '') +
    (replayCount ? ' · ' + esc(replayCount) + ' resumed searches' : '') +
    '</p>' + (receipts ? '<details class="fold"><summary>' + (scan.receipts.length > 1 ? 'Inspect ' + esc(scan.receipts.length) + ' verified transactions' : 'Inspect verified transaction') + '</summary>' + receipts + '</details>' : '') +
    (scan.temporary ? '<p>Source temporarily unavailable. See Saved alerts for the latest result.</p>' : '') +
    ((scan.history_limited || scan.receipt_limit_reached || scan.missing_receipts || scan.source_error) ? '<p>Coverage is partial. Other transactions may be missing.</p>' : '') + '</div>';
}
function liveWatchHtml(result) {
  const o = result.observation;
  const s = result.signal;
  return episodesHtml(result.episodes) +
    '<article class="panel"><p class="kicker">' +
    esc(result.action) +
    '</p><h2>' + esc(o.name) + '</h2><p>' + esc(result.reason) + '</p><p>' +
    usd(o.usd) + ' reserves · ' + date(o.t) +
    '</p>' +
    liveMarketImpact(s, result.config) +
    (s ? '' : '<p class="source">' + link(poolPage(o.pool), 'Public pool page') + ' · ' +
    link(solPrice, 'CoinGecko SOL/USD') + ' · ' + usd(o.sol.usd) + ' as of ' +
    date(o.sol.t) + ' · ' + liveCredit + '</p>' + marketCard(o, o.sol)) +
    (result.episodes?.length ? '' : investigationHtml(result)) +
    '</article>';
}
$("pool-form").onsubmit = (e) => {
  e.preventDefault();
  task(e.submitter, "watch-status", async () => {
    $("watch-results").replaceChildren();
    lastLive = await api("/api/pool", {
      pool: $("pool-id").value.trim(),
      config: config(),
    });
    $("watch-results").innerHTML = liveWatchHtml(lastLive);
    focusWatchResults();
  });
};
$("attach-form").onsubmit = (e) => {
  e.preventDefault();
  task(e.submitter, "watch-status", async () => {
    const x = await api("/api/attach", {
      pool: $("pool-id").value.trim(),
      signature: $("attach-sig").value.trim(),
      config: config(),
    });
    const receiptStatuses = {
      outside_window: "Outside the observation window",
      identity_unverified: "Pool or token identity unavailable",
      different_identity: "Different pool or token",
      failed_transaction: "Transaction failed",
      verified_withdrawal_in_window: "Verified withdrawal inside the window",
      matching_receipt_in_window: "Matching receipt inside the window",
    };
    $("watch-results").innerHTML =
      '<article class="panel"><h2>Receipt against your window</h2><h3>' +
      esc(
        x.signal.active
          ? "Reserve alert thresholds crossed"
          : "Reserve alert thresholds not met",
      ) +
      "</h3><p>" +
      esc(adjustedReserveMove(x.signal, x.thresholds)) + "</p>" +
      reserveThresholdSummary(x.signal, x.thresholds) + "<h3>Receipt check · " +
      esc(receiptStatuses[x.receipt_window.status] || x.receipt_window.status) +
      "</h3><p>Observed " +
      esc(date(x.receipt_window.window_start)) +
      " to " +
      esc(date(x.receipt_window.window_end)) +
      ".</p>" +
      x.receipt_window.reasons
        .map((reason) => "<p>" + esc(reason) + "</p>")
        .join("") +
      '<p class="source">' + liveCredit + "</p>" +
      Object.entries(x.decisions)
        .map(
          ([mode, decision]) =>
            "<p><b>" +
            esc(lab.rules[mode]) +
            "</b> · " +
            esc(label(decision[0])) +
            "<br>" +
            esc(decision[1]) +
            "</p>",
        )
        .join("") +
      chainHtml(x.receipt, false) +
      "</article>";
  });
};
function showSeries(f, switchedWindow = false) {
  const latest = f.readings[f.readings.length - 1].movement;
  $("watch-results").innerHTML = episodesHtml(f.episodes, false) +
    '<article class="panel"><p class="kicker">' +
    esc(f.origin) +
    " · " +
    esc(f.name) +
    "</p><h2>" +
    f.alerts +
    " threshold crossing" +
    (f.alerts === 1 ? "" : "s") +
    "</h2><p>Each reading is compared with its immediate predecessor. Change the drop and materiality thresholds in Rule lab to test another policy.</p>" +
    ((f.window_audit || f.comparison) && latest && latest.pct > 0
      ? '<p><strong>' + (latest.pct === 100 && Number(f.readings[f.readings.length - 1].usd) > 0 ? 'More than 99.99' : number(latest.pct)) + '% reserve decline</strong> · $' +
        number(latest.size) + ' after adjustment for the SOL price.</p>'
      : '') +
    '<div class="tablebox"><table><thead><tr><th>UTC</th><th>Reserves</th><th>SOL price</th><th>Decision</th></tr></thead><tbody>' +
    f.readings
      .map(
        (x) =>
          "<tr><td>" +
          esc(new Date(x.t).toISOString().slice(11, 19)) +
          "</td><td>" +
          (Number(x.usd) > 0 && Number(x.usd) < 0.01 ? "&lt;$0.01" : usd(x.usd)) +
          "</td><td>$" +
          number(x.sol.usd) +
          "</td><td>" +
          esc(x.state) +
          "</td></tr>",
      )
      .join("") +
    '</tbody></table></div><p class="source">' +
    esc(f.origin) +
    '</p>' + (f.origin === "Synthetic market inputs" ? '<button id="download-samples">Download synthetic sample</button>' : '') + '</article>';
  if (f.receipt) {
    const timing = f.inside_window
      ? "Withdrawal inside the observed interval"
      : "Withdrawal preceded the alert window";
    const delta = Math.abs(f.offset_seconds);
    const why = f.inside_window
      ? "The finalized transaction debited both vaults of this exact pool " +
        delta +
        " seconds after the earlier reading. The later of these two readings shows the reserve drop. Subsequent use of the assets is unknown."
      : "The finalized withdrawal occurred " +
        delta +
        " seconds before the modeled window began. The receipt cannot establish the cause of the later scenario decline.";
    $("watch-results").insertAdjacentHTML(
      "beforeend",
      '<article class="panel"><p class="kicker">Solana evidence</p><h2 id="selected-window" tabindex="-1">' +
        esc(timing) +
        "</h2>" +
        (f.wsol_leg
          ? '<div class="metrics">' +
            metric(number(f.wsol_leg.units), "Wrapped SOL withdrawn") +
            metric(usd(f.wsol_leg.usd), "Scenario value of the SOL leg") +
            metric(
              "$" + number(f.wsol_leg.benchmark.usd),
              "Synthetic SOL price",
            ) +
            "</div>"
          : "") +
        "<p>" +
        esc(why) +
        (f.search
          ? " The agent searched " + esc(f.search.history_count) + " public signature records and examined " + esc(f.search.receipts_examined) + (f.search.receipts_examined === 1 ? " transaction." : " transactions.")
          : "") +
        (f.search && f.search.temporary ? ' The public provider limited further reads during this captured search.' : '') +
        '</p><p class="hint">' +
        (f.window_triggered
          ? "Your thresholds open an alert for this interval."
          : "This interval is below your current thresholds.") +
        '</p><details class="fold"><summary>Inspect verified vault transfers</summary>' +
        chainHtml(f.receipt, true) +
        "</details></article>",
    );
  }
  if (f.comparison) {
    const wide = f.comparison.case === "spx6900";
    $("watch-results").insertAdjacentHTML(
      "beforeend",
      '<article class="panel"><h3>Compare the same withdrawal</h3><p>' +
      'The wrapped SOL vault went from ' + esc(f.comparison.before_sol) + ' to ' +
      esc(f.comparison.after_sol) + ' SOL in the finalized transaction. ' +
      (wide ? 'These readings are 5 minutes 25 seconds apart.' : 'These readings are 65 seconds apart.') +
      '</p><button id="switch-field-window">' +
      (wide ? 'See the 65-second window' : 'See the 5-minute 25-second window') + '</button></article>'
    );
    $("switch-field-window").onclick = (event) =>
      task(event.currentTarget, "watch-status", async () => showSeries(
        await api("/api/field", { case: wide ? "spx6900-short" : "spx6900", config: config() }), true
      ));
  }
  if (f.window_audit) {
    const audit = f.window_audit;
    const transactions = audit.transactions.map((signature, index) =>
      link("https://explorer.solana.com/tx/" + signature, "Swap " + (index + 1))
    ).join(" · ");
    $("watch-results").insertAdjacentHTML(
      "beforeend",
      '<details class="panel fold"><summary>What happened during the alert window?</summary>' +
      '<p>An independent check of the finalized pool history found ' +
      esc(audit.swaps) + ' swaps. The net change in the wrapped SOL vault was ' +
      esc(audit.net_sol) + ' SOL. The larger withdrawal shown above occurred before this window.</p>' +
      '<p class="source">' + transactions + '</p></details>'
    );
  }
  if ($("download-samples")) $("download-samples").onclick = () =>
    download(
      f.readings.map(({ pool, mint, name, usd, t, sol }) => ({
        origin: "Synthetic market inputs",
        pool,
        mint,
        name,
        usd,
        t,
        sol: { usd: sol.usd, t: sol.t },
      })),
      "synthetic-reserve-observations.json",
    );
  focusWatchResults(switchedWindow ? $("selected-window") : $("watch-results"));
}
$("field-run").onclick = (e) =>
  task(e.currentTarget, "watch-status", async () =>
    showSeries(
      await api("/api/field", {
        case: $("field-case").value,
        config: config(),
      }),
    ),
  );
$("import-form").onsubmit = (e) => {
  e.preventDefault();
  task(e.submitter, "watch-status", async () => {
    const file = $("import-file").files[0];
    if (!file || file.size > 64000)
      throw new Error("Choose a JSON file under 64 KB");
    const rows = JSON.parse(await file.text());
    if (e.submitter.id === "investigate-file") {
      const r = await api("/api/observation-scan", { rows, config: config() });
      const pick = r.selected;
      const panel = $("watch-results");
      const decision = pick ? "Investigated the largest qualifying decline" :
        r.measurable ? "No threshold crossing in measurable windows" : "No measurable baseline";
      panel.innerHTML = '<article class="panel"><p class="kicker">' + esc(r.origin) + '</p><h2>' +
        decision + '</h2><p>' + esc(r.eligible) + ' qualifying windows · ' + esc(r.measurable) +
        ' measurable out of ' + esc(r.windows) + ' checked</p>' +
        (pick ? '<p>' + date(pick.start) + ' → ' + date(pick.end) + ' · ' + esc(pick.drop) +
          '% SOL-adjusted decline · ' + usd(pick.size) + '</p><p>' + esc(r.investigation.reason) + '</p>' +
          (r.investigation.receipts || []).map(x => '<p>' + link("https://explorer.solana.com/tx/" + x.signature, "Verified transaction") + ' · ' + date(x.t) + '</p>').join('') +
          (r.investigation.source_error || r.investigation.history_limited || r.investigation.receipt_limit_reached || r.investigation.missing_receipts ? '<p class="hint">Source coverage is partial</p>' : '') : '') + '</article>';
      if (r.overlaps?.length) {
        panel.insertAdjacentHTML("beforeend", '<details class="panel fold"><summary>Check the same receipt against overlapping alerts</summary>' +
          r.overlaps.map(w => '<p>' + date(w.start) + ' → ' + date(w.end) + ' · ' +
            (w.inside ? 'Inside the window' : 'Outside the window') + ' · ' +
            link("https://explorer.solana.com/tx/" + w.signature, "Same verified withdrawal") + '</p>').join('') +
          '<p class="hint">This compares timestamps. The receipt alone does not explain the entire change in pool value.</p></details>');
      }
      focusWatchResults();
    } else {
      showSeries(await api("/api/import", { rows, config: config() }));
    }
  });
};
$("pool-history").onclick = (e) =>
  task(e.currentTarget, "watch-status", async () => {
    const episodes = await api("/api/episodes", { pool: $("pool-id").value.trim() });
    $("watch-results").innerHTML =
      '<article class="panel"><h2>Saved alerts</h2>' +
      (episodes.length === 10 ? '<p>Showing the 10 most recent episodes for this pool</p>' :
        episodes.length ? '' : '<p>No threshold crossings have been recorded for this pool on this device</p>') +
      '</article>' + episodesHtml(episodes);
    focusWatchResults();
  });
let timer = null;
function cancelWatch() {
  if (timer !== null) {
    clearInterval(timer);
    timer = null;
    $("auto-watch").textContent = "Watch twice · 65 s";
    status("watch-status", "Scheduled second capture cancelled");
  }
}
function startGuidedWatch(drop, material) {
  location.hash = "watch";
  navigate();
  $("pool-id").value = exampleWatchPool;
  $("watch-status").scrollIntoView({block: "center"});
  return startScheduledWatch(exampleWatchPool, {...config(), drop, material}, true);
}

async function startScheduledWatch(pool, options, guided = false) {
  if (!pool) {
    status("watch-status", "Enter a pool address or use the example", true);
    return;
  }
  const btn = $("auto-watch");
  if (btn.disabled || timer !== null) return;
  btn.disabled = true;
  $("watch-results").replaceChildren();
  status("watch-status", "Taking the first CoinGecko reading…");
  try {
    const request = {pool, config: options};
    const first = await api("/api/pool", request);
    const due = performance.now() + 65000;
    const setLine = (left) => status("watch-status",
      "Saved " + first.observation.name + " at " + date(first.observation.t) +
      ". Next capture in " + left + " s");
    $("watch-results").innerHTML = guided
      ? '<article class="panel"><h2>First live reading saved</h2><p>This example checks current data with the recorded alert’s ' +
        esc(options.drop) + '% and ' + usd(options.material) + ' thresholds.</p>' +
        marketCard(first.observation, first.observation.sol) + '</article>'
      : liveWatchHtml(first);
    btn.textContent = "Stop scheduled capture";
    setLine(65);
    if (location.hash === "#watch") {
      $("watch-results").focus({preventScroll: true});
      $("watch-status").scrollIntoView({block: "center"});
    }
    timer = setInterval(async () => {
      const left = Math.ceil((due - performance.now()) / 1000);
      if (left > 0) {
        setLine(left);
        return;
      }
      clearInterval(timer);
      timer = null;
      btn.textContent = "Watch twice · 65 s";
      await task(btn, "watch-status", async () => {
        const second = await api("/api/pool", request);
        if (guided && (second.previous?.t !== first.observation.t || !second.signal)) {
          throw new Error("The readings could not be compared as one pair. Start the guided check again.");
        }
        lastLive = second;
        $("watch-results").innerHTML = (guided
          ? '<p class="hint">Fresh CoinGecko comparison on the example pool</p>'
          : '') + liveWatchHtml(second);
        if (location.hash === "#watch") focusWatchResults();
      });
    }, 1000);
  } catch (err) {
    status("watch-status", err.message, true);
  } finally {
    btn.disabled = false;
  }
}
$("auto-watch").onclick = () => {
  if (timer !== null) cancelWatch();
  else startScheduledWatch($("pool-id").value.trim(), config());
};
api("/api/start")
  .then((v) => {
    lab = v;
    preview();
  })
  .catch((e) => status("lab-status", e.message, true));
