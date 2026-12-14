# Run the shared demo

The demo serves one workbench with a separate watch history for each browser session. Demo alerts live in memory. Reloading the page in the same browser preserves them. After 30 minutes of inactivity, 12 hours total, manual erasure or a service restart, the next visit starts a fresh workspace. Browsers must accept first-party session cookies.

## On your computer

Extract the full ZIP. On macOS open **Start Demo.command**, or run the following from the extracted directory with Python 3.10 or newer.

```sh
python3 -B -m witness demo --open
```

On Windows use `py -3 -m witness demo --open`. The command prints the local URL. The macOS launcher selects an available port automatically. To rehearse two visits, open the same URL in a normal window and a private window. For the personal loopback launcher with the same session controls, use `python3 -B -m witness ui --open`. End either program with Ctrl+C.

## Behind an HTTPS endpoint

Transfer the same extracted files to the server. Use a single long-running WSGI application process behind an HTTPS reverse proxy. Configure the proxy to forward the original Host and Origin, route all paths at the root to the app and bypass shared caching. The settings below assume the proxy and application share a host. Set `WITNESS_DEMO_ORIGIN` to the browser-facing HTTPS origin with no trailing slash. On Render, the app uses the platform's `RENDER_EXTERNAL_URL` when no explicit origin is set. Provider keys belong in the server environment. Before starting an external service, verify that the actual CoinGecko plan or written permission covers the intended presentation of data. Keep the basis and validity dates privately. Set `WITNESS_DISPLAY_AUTHORIZATION` to the verified route: `pro` for the paid/sponsored key, `demo` for the demo key or `public` for keyless endpoints. Use the latter two only if the terms or express permission cover this external display. The service checks that the selected route and configured credentials agree. A successful API request alone cannot establish display rights. Set `WITNESS_HOST_PRIVACY` to the true English disclosure for the chosen infrastructure, including host, region, access-log fields and retention, RPC recipient, international transfers and applicable safeguards. This text appears verbatim as escaped text on the privacy page. The factory requires both settings. Changes to the notice change the session agreement version. [CoinGecko API terms](https://www.coingecko.com/en/api_terms)

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: --require-hashes -r requirements-hosting.txt
export WITNESS_DEMO_ORIGIN=https://demo.example.org
.venv/bin/waitress-serve --listen=127.0.0.1:8775 --threads=8 --max-request-body-size=65536 --outbuf-overflow=16777216 --call witness.demo:create_app
```

### Short-term Render judge service

The [public judge preview](https://liquidity-witness-preview.onrender.com/) serves the recorded Solana decision and its receipt from a [Render Static Site](https://render.com/docs/static-sites). It works while the [full workbench](https://liquidity-witness-judge.onrender.com/) starts. The root `render.yaml` defines the two services. Build the static files locally with `python3 -B -m witness.judge_preview judge-dist`. The build reruns the recorded evidence check and copies only the displayed public receipt, HTML and brand assets.

The Python workbench runs on a free service in Singapore and uses `/terms.html` for its health check without creating a visitor session. It can sleep after 15 minutes without traffic, take about a minute to wake, and lose in-memory sessions on restart. Hobby service logs are retained for seven days in the service region. Dashboard HTTP request logs require a Pro workspace. See [Render free-service limits](https://render.com/docs/free) and [logging details](https://render.com/docs/logging).

This service was created from Render's public Git repository flow using `https://github.com/blackxx87/liquidity-witness`, branch `candidate-1.9.0`. The branch in `render.yaml` matches that deployment. Do not assume commits to the public repository deploy automatically; deploy later changes from Render after reviewing them. Keep `COINGECKO_PRO_API_KEY` in the Render secret environment, keep `WITNESS_DISPLAY_AUTHORIZATION` at `pro`, and provide a truthful English `WITNESS_HOST_PRIVACY` disclosure for the actual service. Never add the key to Git, the Blueprint, or an archive. The application derives its origin from Render's `RENDER_EXTERNAL_URL`. Each visitor must read the terms and privacy notice and choose either the offline replay or live tools. Confirm both routes, provider calls and session isolation from two browser profiles before representing the live path as fully verified.

The local launcher and Waitress use the same WSGI application. HTTPS responses use a Secure, HttpOnly, host-only session cookie, HSTS, a restrictive Content Security Policy, `nosniff`, no referrer, and a Permissions Policy that disables camera, geolocation and microphone. HSTS is omitted for loopback HTTP. Watch data is specific to the process. A process restart drops the demo sessions.

A workspace keeps up to four resumable pool investigations and 256 historical observations. Resuming preserves the original window, threshold and verified receipts. After a workspace expires, a previously saved individual decision can still be read offline.

The session limit is 64 workspaces with up to four simultaneous source-backed investigations. Source-backed actions are limited to 20 per visitor and 60 across visitors in a rolling minute. Each action may perform several upstream requests under the engine’s own read budgets. The app reports a busy service or unavailable source so visitors can retry. Configure upstream API credentials, provider budgets and hosting access logs for the actual service.

## Check the transferred copy

Open the HTTPS URL in two separate browser profiles. Select SPX6900 in one and LAURA in the other. Each result links to its finalized transaction evidence. In Reserve watch, collect observations and compare **Saved alerts** from both profiles. Return to each profile to verify its own history. Also check the coin-price attribution and the on-screen message if the price provider is unavailable.

## Retention and previous installations

Market observations, incident records and pending retries use in-memory SQLite with memory-only temporary tables. Historic quotes are reusable for at most five minutes. The application expires old records on access and sweeps memory every five seconds. An active request can finish in its retired workspace. Ending a session immediately prevents further access to it. The app has no API for exporting a historical market dataset. The downloadable exercise contains synthetic market readings.

Keep request bodies, cookies, live API responses and keys out of proxy logs, tracing and backups. Protect host memory and any swap, crash dumps or diagnostics with appropriate access controls and encryption. If API access ends, stop every affected instance, discard its runtime and remove any saved copies and backups as required by the provider terms. Operator-managed or user-saved copies require separate handling.

This edition never reads or migrates the personal SQLite files used by older versions. After stopping old processes, inspect the previous storage directory (default `~/.liquidity-witness/`, or the earlier `WITNESS_DATA_DIR`). To erase legacy watch data, remove `observations.sqlite3`, any associated journal, WAL and SHM files, and copies in backups under your control. Removing the new session cookie alone does not erase a legacy database.
