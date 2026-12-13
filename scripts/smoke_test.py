"""Post-deploy smoke test (spec 031, Track B4).

**This is not part of CI.** It runs AFTER the stack is up, against a real environment, and
by default it makes **no LLM call**. Its job is to prove the deployment is alive and the
boundary holds, not that the model is good.

Standard library only, so it runs anywhere: a laptop, a CI runner, or a shell inside the
platform.

    # The five checks, free.
    python scripts/smoke_test.py --base-url http://localhost:8501 --ai-url http://api:8000

    # Also one real estimation (billed, opt-in).
    python scripts/smoke_test.py --base-url http://localhost:8501 \
        --ai-url http://api:8000 --with-estimate

What it checks:

  1. The UI answers on its public URL.                          (the entry point)
  2. Its health probe is green.                                 (the UI is ready)
  3. The API does NOT answer from the host.                     (the boundary)
  4. The API answers on its service name inside the network,    (internal reachability)
     and its probes need no token.                              (the probes are exempt)
  5. An unauthenticated call to a guarded route is rejected.    (the door)
  4b. [--with-estimate] One real estimation returns a result.   (the whole path, billed)

Exit code 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

GREEN, RED, YELLOW, DIM, RESET = "\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[0m"

#: A transcript that clears the endpoints' 100-character floor.
SAMPLE_TRANSCRIPT = (
    "Discovery workshop with the operations team. We need a customer portal with "
    "self-service billing, a support ticketing integration and an admin dashboard for "
    "the finance group. The billing system is a legacy SOAP service with no "
    "documentation; the ticketing tool exposes a documented REST API. We want SSO via "
    "the corporate identity provider, and a first release in one quarter. Reporting is "
    "read-only and can come after launch."
)


class Results:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0
        self.skipped = 0

    def ok(self, name: str, detail: str = "") -> None:
        self.passed += 1
        print(f"  {GREEN}PASS{RESET}  {name}" + (f"  {DIM}{detail}{RESET}" if detail else ""))

    def fail(self, name: str, detail: str = "") -> None:
        self.failed += 1
        print(f"  {RED}FAIL{RESET}  {name}" + (f"  {DIM}{detail}{RESET}" if detail else ""))

    def skip(self, name: str, detail: str = "") -> None:
        self.skipped += 1
        print(f"  {YELLOW}SKIP{RESET}  {name}" + (f"  {DIM}{detail}{RESET}" if detail else ""))


def _get(url: str, *, timeout: float = 5.0, headers: dict | None = None):
    """Return ``(status, body_bytes)``, or raise ``urllib.error.URLError`` on a refusal."""
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:  # a status we want to inspect, not a crash
        return exc.code, exc.read()


def _post_json(url: str, payload: dict, *, timeout: float = 300.0, headers: dict | None = None):
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _url_is_unreachable(url: str, *, timeout: float = 3.0) -> tuple[bool, str]:
    """True when the URL refuses or times out — which, for the host API port, is the point."""
    try:
        status, _body = _get(url, timeout=timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return True, type(exc).__name__
    return False, f"answered {status}"


def check_ui(results: Results, base_url: str) -> None:
    try:
        status, _body = _get(base_url)
    except Exception as exc:  # noqa: BLE001
        results.fail("the UI answers", type(exc).__name__)
        return
    results.ok("the UI answers", f"HTTP {status}") if status < 500 else results.fail(
        "the UI answers", f"HTTP {status}"
    )


def check_ui_health(results: Results, base_url: str) -> None:
    try:
        status, _body = _get(f"{base_url.rstrip('/')}/_stcore/health")
    except Exception as exc:  # noqa: BLE001
        results.fail("the UI health probe is green", type(exc).__name__)
        return
    (results.ok if status == 200 else results.fail)("the UI health probe is green", f"HTTP {status}")


def _inside_container() -> bool:
    """Whether this process runs inside a container (the compose network).

    The boundary check is only meaningful from OUTSIDE: inside the network
    ``localhost:8000`` is the API itself, so 'it answered' proves nothing about whether the
    port is published. Without this guard the check accuses a healthy stack of leaking.
    """
    from pathlib import Path

    return Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()


def check_boundary(results: Results, host_ai_url: str) -> None:
    """The API must NOT be reachable from the host. A failure here is the whole point.

    Skipped (not passed, not failed) when run from inside the network, because the answer
    there says nothing about the boundary — see ``_inside_container``.
    """
    if _inside_container():
        results.skip(
            "the API is unreachable from the host",
            "run from inside a container; run this from the host to check the boundary",
        )
        return
    unreachable, detail = _url_is_unreachable(f"{host_ai_url.rstrip('/')}/health")
    if unreachable:
        results.ok("the API is unreachable from the host", detail)
    else:
        results.fail("the API is unreachable from the host", f"{detail} — the port is published")


def check_internal_api(results: Results, ai_url: str) -> None:
    base = ai_url.rstrip("/")
    try:
        status, body = _get(f"{base}/health")
    except Exception as exc:  # noqa: BLE001
        results.fail("the API answers inside the network", type(exc).__name__)
        return
    if status == 200 and b"healthy" in body:
        results.ok("the API answers inside the network", f"HTTP {status}")
    else:
        results.fail("the API answers inside the network", f"HTTP {status}")

    try:
        status, _ = _get(f"{base}/health/ready")
    except Exception as exc:  # noqa: BLE001
        results.fail("the readiness probe is reachable without a token", type(exc).__name__)
        return
    if status in (200, 503):
        results.ok("the readiness probe is reachable without a token", f"HTTP {status}")
    else:
        results.fail("the readiness probe is reachable without a token", f"HTTP {status}")


def check_the_door(results: Results, ai_url: str) -> None:
    """An unauthenticated call to a guarded route must be 401 when a token is configured.

    When no token is configured the guard is deliberately off, so the check is reported as
    skipped rather than passed — a pass would imply protection that is not there.
    """
    try:
        status, _ = _get(f"{ai_url.rstrip('/')}/api/v1/usage")
    except Exception as exc:  # noqa: BLE001
        results.fail("a guarded route needs the token", type(exc).__name__)
        return
    if status == 401:
        results.ok("a guarded route needs the token", "HTTP 401")
    elif status == 200:
        results.skip("a guarded route needs the token", "HTTP 200 — no token configured")
    else:
        results.fail("a guarded route needs the token", f"HTTP {status}")


def check_end_to_end(results: Results, ai_url: str, token: str | None) -> None:
    """One REAL estimation. Billed, and only reached when ``--with-estimate`` is passed."""
    headers = {"X-Service-Token": token} if token else {}
    try:
        status, body = _post_json(
            f"{ai_url.rstrip('/')}/v1/estimate/from-transcript",
            {"transcript": SAMPLE_TRANSCRIPT, "top_k": 3},
            headers=headers,
        )
    except Exception as exc:  # noqa: BLE001
        results.fail("an end-to-end estimation returns a result", type(exc).__name__)
        return
    if status != 200:
        results.fail("an end-to-end estimation returns a result", f"HTTP {status}")
        return
    try:
        payload = json.loads(body)
    except ValueError:
        results.fail("an end-to-end estimation returns a result", "non-JSON body")
        return
    estimate = payload.get("estimate") or {}
    if estimate:
        results.ok(
            "an end-to-end estimation returns a result",
            f"grounded={payload.get('grounded')}",
        )
    else:
        results.fail("an end-to-end estimation returns a result", "no estimate in the body")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Post-deploy smoke test (spec 031).")
    parser.add_argument(
        "--base-url",
        default="http://localhost:8501",
        help="The UI's public URL (the only published entry point).",
    )
    parser.add_argument(
        "--ai-url",
        default="http://api:8000",
        help="The API's URL INSIDE the network. Not reachable from the host by design.",
    )
    parser.add_argument(
        "--host-ai-url",
        default="http://localhost:8000",
        help="The API's HOST URL — must be unreachable. Used for the boundary check.",
    )
    parser.add_argument(
        "--token",
        default=None,
        help="X-Service-Token value, for the guarded calls. Omit when no token is configured.",
    )
    parser.add_argument(
        "--with-estimate",
        action="store_true",
        help="Also run ONE real estimation. Billed; off by default so the free checks stay free.",
    )
    args = parser.parse_args(argv)

    print("\n" + "=" * 78)
    print(" Session 15 — smoke test")
    print(f" ui={args.base_url}  api={args.ai_url}  host-api={args.host_ai_url}")
    print("=" * 78 + "\n")

    results = Results()
    check_ui(results, args.base_url)
    check_ui_health(results, args.base_url)
    check_boundary(results, args.host_ai_url)
    check_internal_api(results, args.ai_url)
    check_the_door(results, args.ai_url)
    if args.with_estimate:
        check_end_to_end(results, args.ai_url, args.token)
    else:
        results.skip("an end-to-end estimation returns a result", "--with-estimate not passed")

    print(
        f"\n  {results.passed} passed, {results.failed} failed, {results.skipped} skipped\n"
    )
    return 0 if results.failed == 0 else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
