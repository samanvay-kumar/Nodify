"""Demo calls to a workflow's trigger URL (ARCHITECTURE §8).

    uv run python -m scripts.trigger send HOOK_URL '{"ticket_id": "T-1", "category": "fee"}'
        [--mode sync|async] [--key IDEMPOTENCY_KEY] [--wait SECONDS]
    uv run python -m scripts.trigger duplicate HOOK_URL PAYLOAD [--key KEY]
    uv run python -m scripts.trigger burst HOOK_URL PAYLOAD [--count N]

HOOK_URL is the full URL the seed prints. The hook token in it is a credential, so output
never repeats the URL, and poll tokens are shown only by their first characters.
"""

import argparse
import json
import sys
import time
import uuid
from collections import Counter
from typing import Any
from urllib.parse import urlsplit

import httpx

WAITING = {"queued", "running"}


def _short(token: str | None) -> str:
    return f"{token[:8]}…" if token else "-"


def _summary(response: httpx.Response) -> str:
    body = response.json()
    if not response.is_success:
        error = body.get("error", {})
        return f"HTTP {response.status_code} {error.get('code')}: {error.get('message')}"
    parts = [f"HTTP {response.status_code}", f"run_id={body['run_id']}", f"status={body['status']}"]
    if "poll_token" in body:
        parts.append(f"poll_token={_short(body['poll_token'])}")
    if body.get("error"):
        parts.append(f"error={json.dumps(body['error'])}")
    if body.get("output") is not None:
        parts.append(f"output={json.dumps(body['output'])}")
    return " ".join(parts)


def post(
    client: httpx.Client, url: str, payload: Any, *, mode: str, key: str | None
) -> httpx.Response:
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(url, params={"mode": mode}, json=payload, headers=headers)


def wait(client: httpx.Client, hook_url: str, accepted: dict[str, Any], seconds: float) -> None:
    """Poll the status URL until the run leaves queued/running or the time runs out."""
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(hook_url))
    headers = {"X-Poll-Token": accepted["poll_token"]}
    deadline = time.monotonic() + seconds
    last = accepted["status"]
    while True:
        body = client.get(origin + accepted["status_url"], headers=headers).json()
        if body["status"] != last:
            print(f"  status -> {body['status']}")
            last = body["status"]
        if body["status"] not in WAITING or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    if body.get("error"):
        print(f"  error={json.dumps(body['error'])}")
    if body.get("output") is not None:
        print(f"  output={json.dumps(body['output'])}")


def send(client: httpx.Client, args: argparse.Namespace) -> int:
    response = post(client, args.url, args.payload, mode=args.mode, key=args.key)
    print(_summary(response))
    if response.status_code == 202 and args.wait > 0:
        wait(client, args.url, response.json(), args.wait)
    return 0 if response.is_success else 1


def duplicate(client: httpx.Client, args: argparse.Namespace) -> int:
    key = args.key or f"demo-{uuid.uuid4()}"
    first = post(client, args.url, args.payload, mode="async", key=key)
    second = post(client, args.url, args.payload, mode="async", key=key)
    print(f"first:  {_summary(first)}")
    print(f"second: {_summary(second)}")
    if not (first.is_success and second.is_success):
        return 1
    a, b = first.json(), second.json()
    same = a["run_id"] == b["run_id"] and a["poll_token"] == b["poll_token"]
    print(f"same run and poll token: {same}")
    return 0 if same else 1


def burst(client: httpx.Client, args: argparse.Namespace) -> int:
    statuses = Counter(
        post(client, args.url, args.payload, mode="async", key=None).status_code
        for _ in range(args.count)
    )
    print(
        "responses: "
        + ", ".join(f"{count}x HTTP {code}" for code, count in sorted(statuses.items()))
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, helptext in (
        ("send", "One trigger; optionally wait for the run"),
        ("duplicate", "The same Idempotency-Key twice; checks the run and poll token match"),
        ("burst", "Many async triggers at once, to show the per-tenant rate limit (429)"),
    ):
        command = commands.add_parser(name, help=helptext)
        command.add_argument("url", help="The workflow's full trigger URL")
        command.add_argument("payload", type=json.loads, help="JSON payload")
    commands.choices["send"].add_argument("--mode", choices=("async", "sync"), default="async")
    commands.choices["send"].add_argument("--key", help="Idempotency-Key header")
    commands.choices["send"].add_argument(
        "--wait", type=float, default=0, help="Seconds to poll a 202 run for its outcome"
    )
    commands.choices["duplicate"].add_argument("--key", help="Default: a fresh random key")
    commands.choices["burst"].add_argument("--count", type=int, default=70)
    args = parser.parse_args()

    handler = {"send": send, "duplicate": duplicate, "burst": burst}[args.command]
    with httpx.Client(timeout=60) as client:
        try:
            return handler(client, args)
        except httpx.HTTPError as exc:
            # The exception text includes the URL, and with it the hook token.
            print(f"request failed: {type(exc).__name__}", file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main())
