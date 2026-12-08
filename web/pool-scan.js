const scanDecisions = {
  matched: ["Withdrawal verified", "The decoded withdrawal matches the vault, transaction and net debit."],
  partial_match: ["Part of the debit remains open", "The pool has a verified withdrawal in this transaction, but its transferred amount differs from the net vault debit."],
  earlier: ["Keep the cause open", "A verified withdrawal occurred before this review window. It cannot explain the later debit in a different transaction."],
  unattributed: ["Keep the cause open", "The vault lost wrapped SOL. The inspected instructions do not establish a matching liquidity withdrawal."],
  quiet: ["No vault debit in this window", "The finalized records inspected for this minute contain no decrease in this wrapped SOL vault."],
  no_activity: ["No successful activity found", "The available index returned no successful pool transactions. There is no activity window to assess."],
  incomplete: ["Evidence incomplete", "The available records do not support a conclusion about this window."],
  unsupported: ["Pool outside vault coverage", "This check supports wrapped SOL vaults on PumpSwap and Meteora DAMM v2. Reserve watch can check aggregate reserves for other indexed pools."],
};
const scanUsd = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", maximumFractionDigits: 2});
const scanReceipt = (sig, title) => link("https://explorer.solana.com/tx/" + sig, title);

function renderScan(r) {
  const [headline, explanation] = scanDecisions[r.state] || scanDecisions.incomplete;
  const c = r.coverage;
  const m = r.selected;
  let html = '<article class="panel"><div class="scan-evidence"><p class="kicker">' + esc(r.source) + '</p><h2>' + esc(headline) +
    '</h2><p>' + esc(explanation) + '</p>';
  if (m) {
    html += '<div class="metrics">' + metric(m.debit, "Wrapped SOL debited") +
      metric(m.before, "Vault balance before (SOL)") +
      metric(m.after, "Vault balance after (SOL)") + '</div><p class="source">' +
      scanReceipt(m.signature, "Inspect selected transaction") + ' · ' + date(m.t) + '</p>';
    if (r.earlier) html += '<p>' + esc(r.earlier.withdrawn) + ' wrapped SOL withdrawn ' +
      Math.round((Date.parse(m.t) - Date.parse(r.earlier.t)) / 1000) + ' seconds before the selected debit · ' +
      scanReceipt(r.earlier.signature, "Inspect earlier withdrawal") + '</p>';
  }
  html += '</div>';
  if (m) {
    html += '<div class="scan-policy"><h3>' + esc(r.priority) + '</h3><p>' +
      (r.usd == null ? 'USD valuation unavailable' : scanUsd.format(r.usd) + ' at execution') +
      ' · Review threshold ' + scanUsd.format(r.threshold) + '</p>';
    if (r.benchmark) html += '<p class="source">SOL/USD as of ' + date(r.benchmark.t) + ' · ' +
      link(r.benchmark.url, "Historical price") + ' · ' + liveCredit + '</p>';
    html += '</div>';
  }
  if (c.start) html += '<p class="hint">' + (c.complete ? 'Window checked' : 'Partial window coverage') + ' · ' +
    esc(c.checked) + ' of ' + esc(c.window) + ' indexed successful transactions checked in the selected minute · ' + esc(c.context_checked) + ' earlier checked</p>';
  for (const w of r.warnings || []) html += '<p class="warning">' + esc(w) + '</p>';
  html += '<details class="fold"><summary>Sources and search window</summary><p>' +
    link("https://explorer.solana.com/address/" + r.pool, "Pool on Solana Explorer") +
    (r.vault ? ' · ' + link("https://explorer.solana.com/address/" + r.vault, "Wrapped SOL vault") : '') + '</p>';
  if (c.start) html += '<p>' + date(c.start) + ' to ' + date(c.end) + ' · ' + c.indexed +
    ' indexed signature records. The agent ranks verified vault debits by amount in the selected minute. By default the window ends at the latest successful pool activity. A partial search may miss a larger debit.</p>';
  html += '</details><div class="actions"><a id="scan-watch" href="#watch">Monitor total pool reserves</a></div></article>';
  $("scan-result").innerHTML = html;
  $("scan-watch").onclick = () => { $("pool-id").value = r.pool; };
}
function clearScan() {
  $("scan-result").replaceChildren();
  status("scan-status", "");
}
$("scan-case").onchange = () => {
  const own = $("scan-case").value === "own";
  $("scan-pool-label").hidden = !own;
  $("scan-pool").required = own;
  clearScan();
  if (own) $("scan-pool").focus();
};
$("scan-pool").oninput = clearScan;
$("scan-floor").oninput = clearScan;
$("scan-end").oninput = clearScan;
$("scan-form").onsubmit = async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const params = {case: $("scan-case").value, pool: $("scan-pool").value.trim(), material: Number($("scan-floor").value), end: $("scan-end").value ? $("scan-end").value + "Z" : null};
  clearScan();
  for (const element of form.elements) element.disabled = true;
  const panel = $("scan-result");
  panel.setAttribute("aria-busy", "true");
  status("scan-status", "Reading finalized pool activity and checking the historical price…");
  try {
    const result = await api("/api/pool-scan", params);
    renderScan(result);
    status("scan-status", "");
    if (!$("investigate").hidden) panel.focus();
  } catch (error) {
    status("scan-status", error.message, true);
  } finally {
    panel.removeAttribute("aria-busy");
    for (const element of form.elements) element.disabled = false;
  }
};
