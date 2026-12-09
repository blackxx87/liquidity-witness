"""Loopback-only HTTP UI. All market requests originate in the local Python process."""


from .engine import field_replay, run_lab
from .sources import stamp
from .live import (
    compare_own,
    flow_bounds,
    history,
    import_watch,
    inspect_live,
    observe,
    saved_episodes,
)
from .withdrawal import verify_withdrawal
from .pool_scan import scan_pool
from .field_cases import replay_observed_alert
from .observation_scan import scan_observations

CONTENT_POLICY = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"

ASSETS = {
    "/": "index.html",
    "/style.css": "style.css",
    "/app.js": "app.js",
    "/session.js": "session.js",
    "/market-evidence.js": "market-evidence.js",
    "/pool-scan.js": "pool-scan.js",
    "/brand/vertrix-logo.svg": "brand/vertrix-logo.svg",
    "/brand/vertrix-logo-flat.svg": "brand/vertrix-logo-flat.svg",
    "/brand/vertrix-symbol.svg": "brand/vertrix-symbol.svg",
    "/brand/manrope.woff2": "brand/manrope.woff2",
}


class UnknownOperation(ValueError):
    pass


def dispatch(path, data, cases, reports):
    if path == "/api/lab":
        result = run_lab(cases, reports, data)
    elif path == "/api/pool-scan":
        result = scan_pool(data)
    elif path == "/api/withdrawal":
        result = verify_withdrawal(data.get("config", {}))
    elif path == "/api/observed-alert":
        result = replay_observed_alert()
    elif path == "/api/field":
        result = field_replay(
            data.get("config", data), data.get("case", "strk")
        )
    elif path == "/api/observation-scan":
        result = scan_observations(data["rows"], data.get("config", {}))
    elif path == "/api/import":
        result = import_watch(data["rows"], data.get("config", {}))
    elif path == "/api/flow":
        result = flow_bounds(
            data["origin"],
            data["other"],
            data["deposit"],
            data.get("route", "mixed"),
        )
    elif path == "/api/transaction":
        result = inspect_live(data["signature"], data.get("config", {}))
    elif path == "/api/pool":
        result = observe(data["pool"], data.get("config", {}))
        if result.get("investigation"):
            span = (
                stamp(result["previous"]["t"]),
                stamp(result["observation"]["t"]),
            )
            result["episodes"] = saved_episodes(data["pool"], focus=span)
    elif path == "/api/episodes":
        result = saved_episodes(data["pool"])
    elif path == "/api/history":
        result = history(data["pool"])
    elif path == "/api/attach":
        result = compare_own(
            data["pool"], data["signature"], data.get("config", {})
        )
    else:
        raise UnknownOperation("Unknown operation")
    return result


def serve(port):
    from .demo import local_server
    return local_server(port)
