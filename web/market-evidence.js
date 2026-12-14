const solPrice = "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd&include_last_updated_at=true";
function publicHour(price) {
  const t = Date.parse(price.t) / 1000;
  return "https://api.coingecko.com/api/v3/coins/solana/market_chart/range?vs_currency=usd&interval=hourly&from=" + (t - 1) + "&to=" + (t + 1);
}
const poolPage = pool => "https://www.geckoterminal.com/solana/pools/" + encodeURIComponent(pool);
const evidenceRow = (label, value) => "<dt>" + esc(label) + "</dt><dd>" + esc(value) + "</dd>";
const scanMoney = new Intl.NumberFormat("en-US", {style:"currency", currency:"USD", minimumFractionDigits:2, maximumFractionDigits:2});

function inPublicHistory(price) {
  return Date.now() - Date.parse(price.t) < 365 * 86400000;
}

function valuationLines(price, units, value, event, threshold) {
  return [
    ["Transaction (UTC)", date(event)],
    ["Hourly observation (UTC)", date(price.t)],
    ["Age at transaction", Math.floor(price.age_seconds / 60) + " min " + price.age_seconds % 60 + " s"],
    ["Retrieved (UTC)", date(price.retrieved_at)],
    ["Calculation", units + " WSOL × " + price.usd + " USD/SOL = " + value + " USD"],
    ["Review threshold", threshold + " USD (inclusive)"],
  ];
}

function valuationCard(price, units, value, event, threshold) {
  const rows = valuationLines(price, units, value, event, threshold);
  return '<details class="fold market-card"><summary>Verify the USD estimate</summary>' +
    '<dl>' + rows.map(([k,v]) => evidenceRow(k,v)).join('') + '</dl>' +
    '<p>CoinGecko timestamps the observation at the start of the transaction’s UTC hour. See “Retrieved (UTC)” for when the agent fetched it. The saved decision keeps the value used.</p>' +
    '<p>' + (inPublicHistory(price)
      ? link(publicHour(price), "Check this hourly price on CoinGecko (JSON)")
      : link("https://support.coingecko.com/articles/5723073761-what-granularity-do-you-support-for-historical-data", "This observation is beyond the public one-year history")) + ' · ' + liveCredit + '</p>' +
    '<details class="fold"><summary>Original API request for developers</summary><p>Provider access may be required for this endpoint.</p><code>' + esc(price.url) + '</code></details></details>';
}

function marketCard(pool, sol) {
  if (!pool && !sol) return "";
  const rows = [];
  if (pool) rows.push(["Pool", pool.pool], ["Reserve (USD)", pool.usd], ["Reserve read (UTC)", date(pool.pool_read_at || pool.t)]);
  if (sol) rows.push(["SOL price (USD)", sol.usd], ["Price observation (UTC)", date(sol.t)]);
  const links = [];
  if (pool) links.push(link(poolPage(pool.pool), "Public pool page"));
  if (sol) links.push(link(solPrice, "Current SOL price on CoinGecko (JSON)"));
  return '<details class="fold market-card"><summary>Verify the market observation</summary><dl>' +
    rows.map(([k,v]) => evidenceRow(k,v)).join('') + '</dl><p>' + links.join(' · ') + ' · ' + liveCredit +
    '</p><p class="hint">Public pages show current market context. The values above belong to this observation.</p></details>';
}

function saveDecision(r) {
  const lines = ["Liquidity Witness | Individual investigation", "Recorded (UTC): " + date(r.recorded_at),
    "Pool: " + r.pool, "Source: " + r.source, "Finding: " + (r.finding || (scanDecisions[r.state] || scanDecisions.incomplete)[0]),
    "USD decision: " + r.priority, "Threshold: " + r.threshold + " USD", "Pool on Solana: https://explorer.solana.com/address/" + r.pool];
  const c = r.coverage;
  if (c.start) lines.push("Window (UTC): " + date(c.start) + " to " + date(c.end),
    "Verified " + c.checked + " / " + c.window + " indexed transactions in this minute. Full coverage: " + (c.complete ? "yes" : "no"));
  if (r.selected) lines.push("Selected net debit: " + r.selected.debit + " WSOL",
    "Transaction (UTC): " + date(r.selected.t), "Slot: " + r.selected.slot,
    "Receipt: https://explorer.solana.com/tx/" + r.selected.signature);
  if (r.handoff) {
    lines.push("Operator handoff: " + r.handoff.action, r.handoff.next);
    if (r.handoff.percent) lines.push("Remaining in this SOL vault: " + r.handoff.remaining + " WSOL (" + r.handoff.percent + " of its previous balance)");
  }
  if (r.publication) {
    const ref = r.publication;
    lines.push("Published investigation: " + ref.study, "Published reference receipt: https://explorer.solana.com/tx/" + ref.reference);
    if (ref.net_change != null) lines.push("Vault change in the cited transaction: " + ref.net_change + " WSOL");
  }
  if (r.earlier) lines.push("Earlier withdrawal (outside the window): https://explorer.solana.com/tx/" + r.earlier.signature);
  if (r.benchmark) lines.push(...valuationLines(r.benchmark, r.selected.debit, r.usd, r.selected.t, r.threshold).map(([k,v]) => k + ": " + v),
    "Source: Powered by CoinGecko API — https://www.coingecko.com/en/api/", (inPublicHistory(r.benchmark) ? "Public hourly observation (JSON): " + publicHour(r.benchmark) : "This observation is beyond the public one-year history."));
  lines.push(...(r.warnings || []), "This file preserves the decision as observed. A new investigation can use revised provider data.");
  saveBlob(new Blob([lines.join("\n") + "\n"], {type:"text/plain;charset=utf-8"}), "liquidity-witness-" + r.pool.slice(0,8) + "-" + r.recorded_at.replace(/:/g,"-") + ".txt");
}
