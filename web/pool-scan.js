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
  html += '<div class="operator-brief">';
  const handoff = r.handoff;
  if (handoff) {
    html += '<section class="scan-policy"><p class="kicker">Operator handoff</p><h3>' + esc(handoff.action) +
      '</h3><p>' + esc(handoff.next) + '</p>' +
      (handoff.percent ? '<p class="source">After the transaction: ' + esc(handoff.remaining) + ' WSOL (' + esc(handoff.percent) + ' of this vault’s previous balance).</p>' : '') + '</section>';
  }
  if (r.publication) {
    const p = r.publication;
    html += '<details class="fold"><summary>Compare with the published investigation</summary><p>' +
      'Bitquery identifies a ' + (p.kind === 'trade' ? 'trade' : 'liquidity withdrawal') + ' at ' + date(p.end) + '. The agent searched the pool and minute before this comparison.</p>' +
      (p.net_change != null ? '<p>Cited transaction: ' + esc(p.before) + ' → ' + esc(p.after) + ' WSOL in the vault. Net change: ' + esc(p.net_change) + ' WSOL.</p>' : '') +
      '<p>' + link(p.study, "Read the Bitquery investigation") + ' · ' + scanReceipt(p.reference, "Open the cited transaction") + '</p></details>';
  }
  html += '</div>';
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
      (r.usd == null ? 'USD valuation unavailable' : scanUsd.format(r.usd) + ' estimated at the hourly benchmark') +
      ' · Review threshold ' + scanUsd.format(r.threshold) + '</p>';
    if (r.benchmark) html += '<p class="source">CoinGecko observation · ' + date(r.benchmark.t) + ' · ' +
      Math.floor(r.benchmark.age_seconds / 60) + ' min ' + r.benchmark.age_seconds % 60 + ' s before the movement · ' + liveCredit + '</p>' +
      valuationCard(r.benchmark, m.debit, r.usd, m.t, r.threshold);
    html += '</div>';
  }
  if (c.start) html += '<p class="hint">' + (c.complete ? 'Window checked' : 'Partial window coverage') + ' · ' +
    esc(c.checked) + ' of ' + esc(c.window) + ' indexed successful transactions checked in the selected minute · ' + esc(c.context_checked) + ' earlier checked</p>';
  if (!c.complete && c.start) {
    const missing = c.window - c.checked;
    html += '<p><strong>Partial investigation.</strong> ' + missing + ' indexed transaction' + (missing === 1 ? ' remains' : 's remain') +
      ' unverified in this minute. ' + (c.index_covers_start === false ? 'The index has not reached the start of the minute. ' : '') +
      (m ? 'A larger debit may remain outside the checked records. ' : '') +
      (c.unverifiable ? c.unverifiable + ' cannot be verified from the supplied finalized receipt data. ' : '') +
      (r.resume ? 'Resume to continue from the saved evidence.' : r.field_case ? 'Inspect the pool on Solana Explorer or choose My pool for a live investigation.' : 'Use a different UTC window or inspect the pool on Solana Explorer.') + '</p>';
  }
  if (r.state === "incomplete" && !c.start) {
    html += '<p>The available index could not establish the transaction window. ' +
      (r.requested_end ? 'Requested end: ' + date(r.requested_end) + '. ' : '') +
      (r.resume ? 'Resume to read more of the index.' : r.retry_after ? 'Try this investigation again after ' + esc(r.retry_after) + ' seconds.' : 'Check the pool address and the available UTC dates, then start a new investigation.') + '</p>';
  }
  for (const w of r.warnings || []) html += '<p class="warning">' + esc(w) + '</p>';
  html += '<details class="fold"><summary>Sources and search window</summary><p>' +
    link("https://explorer.solana.com/address/" + r.pool, "Pool on Solana Explorer") +
    (r.vault ? ' · ' + link("https://explorer.solana.com/address/" + r.vault, "Wrapped SOL vault") : '') + '</p>';
  if (c.start) html += '<p>' + date(c.start) + ' to ' + date(c.end) + ' · ' + c.indexed +
    ' indexed signature records. The agent ranks verified vault debits by amount in the selected minute. By default the window ends at the latest successful pool activity. A partial search may miss a larger debit.</p>';
  html += '</details><div class="actions">' +
    (r.resume ? '<button type="button" id="scan-resume">Resume this window</button>' : '') +
    '<button type="button" id="save-scan">Save this decision</button><a id="scan-watch" href="#watch">Monitor total pool reserves</a></div></article>';
  $("scan-result").innerHTML = html;
  $("save-scan").onclick = () => saveDecision(r);
  if (r.resume) {
    const button = $("scan-resume");
    button.onclick = () => runScan({resume:r.resume}, button);
    setResumeWait(button, r.retry_after);
  }
  $("scan-watch").onclick = () => { $("pool-id").value = r.pool; };
}
let resumeTimer;
function setResumeWait(button, seconds) {
  clearTimeout(resumeTimer);
  if (!(seconds > 0)) return;
  button.disabled = true;
  button.textContent = "Resume after " + date(new Date(Date.now() + seconds * 1000));
  resumeTimer = setTimeout(() => {
    button.disabled = false;
    button.textContent = "Resume this window";
  }, seconds * 1000);
}
function clearScan() {
  clearTimeout(resumeTimer);
  $("scan-result").replaceChildren();
  status("scan-status", "");
}
$("scan-case").onchange = () => {
  const own = $("scan-case").value === "own";
  const published = $("scan-case").selectedOptions[0]?.dataset.published === "true";
  $("scan-end").closest("label").hidden = published;
  $("field-moment-label").hidden = !published;
  $("field-moment").value = "event";
  $("scan-pool-label").hidden = !own;
  $("scan-pool").required = own;
  clearScan();
  if (own) $("scan-pool").focus();
};
$("scan-pool").oninput = clearScan;
$("scan-floor").oninput = clearScan;
$("scan-end").oninput = clearScan;
$("field-moment").onchange = clearScan;
$("scan-form").onsubmit = async (event) => {
  event.preventDefault();
  const params = {case: $("scan-case").value, pool: $("scan-pool").value.trim(), material: Number($("scan-floor").value), end: !$("scan-end").closest("label").hidden && $("scan-end").value ? $("scan-end").value + "Z" : null};
  if (!$("field-moment-label").hidden) params.moment = $("field-moment").value;
  await runScan(params);
};
async function runScan(params, resumeButton) {
  const form = $("scan-form");
  if (resumeButton) resumeButton.disabled = true;
  else clearScan();
  for (const element of form.elements) element.disabled = true;
  const panel = $("scan-result");
  panel.setAttribute("aria-busy", "true");
  status("scan-status", "Reading finalized pool activity and checking the historical price…");
  try {
    const result = await api("/api/pool-scan", params);
    renderScan(result);
    status("scan-status", "");
    if (!$("investigate").hidden) {
      panel.focus({preventScroll: true});
      panel.scrollIntoView({block: "start"});
    }
  } catch (error) {
    status("scan-status", error.message, true);
    if (resumeButton) {
      resumeButton.disabled = false;
      setResumeWait(resumeButton, error.retryAfter);
    }
  } finally {
    panel.removeAttribute("aria-busy");
    for (const element of form.elements) element.disabled = false;
  }
}

function renderObservedAlert(r) {
  const proof = r.proofs[0];
  const panel = $("observed-result");
  const period = date(r.start.t) + " to " + date(r.end.t);
  const change = "About " + usd(r.approximate_usd) + " of SOL-adjusted reserve decline";
  const policy = "The monitor opened a review at a " + r.percent_threshold + "% decline and a " + usd(r.size_threshold) + " minimum.";
  const nextAction = proof ? "Escalate the verified withdrawal. Confirm current exit liquidity." : "Keep this alert open and verify source coverage.";
  const verdict = proof ? "Escalate this withdrawal" : "Keep this alert open";
  const advice = proof ? "Almost no wrapped SOL remained in the vault. Check whether the pool still has enough liquidity for users to sell." : r.reason;
  const observedDay = new Intl.DateTimeFormat("en-GB", {day: "numeric", month: "short", year: "numeric", timeZone: "UTC"}).format(new Date(r.start.t));
  let html = '<article class="panel observed-card"><p class="kicker">Recorded Solana alert · <time>' + esc(observedDay) + '</time></p>' +
    '<h1 id="alert-decision" tabindex="-1">' + verdict + '</h1><p class="decision-lead">' + esc(advice) + '</p>';
  if (proof) {
    html += '<div class="metrics">' + metric(proof.withdrawn, "Wrapped SOL withdrawn") +
      metric(proof.remaining, "Wrapped SOL left in the vault") + '</div>';
  }
  html += '<div class="actions alert-actions">' + (proof ? scanReceipt(proof.signature, "Verify the Solana receipt") : '') +
    '<button id="save-observed" type="button">Save alert handoff</button></div>' +
    '<div class="alert-signal"><p><strong>Recorded market estimate</strong> Pool reserves fell by about ' + esc(usd(r.approximate_usd)) +
    ' after adjusting for the SOL price. ' + liveCredit + '</p>' +
    '<p class="hint">Try the same calculation on a public example pool with two fresh readings, about 65 seconds apart</p>' +
    '<button id="run-live-comparison" type="button">Run a live CoinGecko comparison</button></div>';
  const comparisons = r.comparisons.map(item =>
    '<p><strong>' + esc(item.outcome) + '</strong> · ' + esc(item.description) + '<br>' +
    esc(date(item.end)) + ' · ' + link(poolPage(item.pool), 'Public pool page') + '</p>'
  ).join('');
  html += '<details class="fold"><summary>How the agent checked this alert</summary><p>' +
    esc(period) + ' · ' + link(poolPage(r.end.pool), "Public pool page") + '</p><p>' +
    esc(change) + ' (' + esc(r.percent_text) + '). ' + esc(policy) + ' ' + liveCredit + '</p>' +
    (proof ? '<p>The agent searched the interval without a transaction signature and found the withdrawal at ' + esc(date(proof.time)) +
      '. The dollar estimate describes the whole pool. The receipt measures its wrapped SOL leg.</p>' : '') +
    '</details><details class="fold"><summary>Compare two other decisions from live monitoring</summary>' +
    comparisons + '<p class="source">' + liveCredit + '</p></details></article>';
  panel.innerHTML = html;
  $("run-live-comparison").onclick = () => startGuidedWatch(r.percent_threshold, r.size_threshold);
  $("save-observed").onclick = () => {
    const lines = ["Liquidity Witness | Recorded live alert", "Pool: " + r.end.pool, period, change + " (" + r.percent_text + ")", policy, nextAction,
      "Powered by CoinGecko API — https://www.coingecko.com/en/api/", poolPage(r.end.pool), r.reason];
    for (const p of r.proofs) lines.push(date(p.time) + " | Slot " + p.slot, "WSOL withdrawn: " + p.withdrawn, "WSOL remaining in vault: " + p.remaining,
      "Vault: " + p.vault, "https://explorer.solana.com/tx/" + p.signature);
    saveBlob(new Blob([lines.join("\n") + "\n"], {type:"text/plain;charset=utf-8"}), "liquidity-witness-observed-alert.txt");
  };
}

async function showObservedAlert() {
  if (location.hash !== "#alert") return;
  const panel = $("observed-result");
  if (panel.hasAttribute("aria-busy")) return;
  const retry = $("retry-observed");
  if (!panel.firstElementChild) {
    panel.setAttribute("aria-busy", "true");
    retry.hidden = true;
    status("observed-status", "Checking the recorded Solana transactions…");
    try {
      renderObservedAlert(await api("/api/observed-alert", {}));
      status("observed-status", "");
    } catch (error) {
      status("observed-status", error.message, true);
      retry.hidden = false;
      if (location.hash === "#alert") retry.focus();
      return;
    } finally {
      panel.removeAttribute("aria-busy");
    }
  }
  if (location.hash === "#alert") {
    $("alert-decision").focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
}
$("retry-observed").addEventListener("click", showObservedAlert);
window.addEventListener("hashchange", showObservedAlert);
showObservedAlert();
