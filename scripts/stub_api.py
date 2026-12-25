"""A stand-in for the Orinyx API, for testing the GitHub Action with no key and no network.

    python -I scripts/stub_api.py --url-file stub-url.txt --log stub-requests.txt

It listens on 127.0.0.1, writes its address to `--url-file` once it is ready, and appends each
request's method and path (never a header or a body) to `--log`. It checks nothing: each order
below has one fixed, hand-written answer, copied from the captured samples in
`examples/first-run/expected/`, and any other order gets a 422. Its answers are not Orinyx
results. Standard library only.
"""

import argparse
import http.server
import json
import uuid
from pathlib import Path

_LABEL = {
    "source": "openFDA",
    "section": "Dosage and Administration (§2)",
    "sourceId": "5a5b5e3a-6556-a542-e063-6294a90a6d3f",
    "citation": "Warfarin sodium prescribing information (stub)",
    "url": "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm"
    "?setid=5a5b5e3a-6556-a542-e063-6294a90a6d3f",
}
_MONOGRAPH = {
    "source": "FDA OTC Monograph",
    "section": "M013.50(d)(2)",
    "sourceId": "M013.50(d)(2)@v1",
    "citation": "OTC Monograph M013 (stub)",
    "url": "https://www.accessdata.fda.gov/drugsatfda_docs/omuf/monographs/"
    "OTC%20Monograph_M013-Internal%20Analgesic.pdf",
}
_SUPPORTED = {
    "claimType": "dose_range",
    "verdict": "supported",
    "severity": "none",
    "explanation": "Stub answer: agrees with the cited label text.",
    "citation": _LABEL,
}
# Order text as sent -> the rows it gets.
ANSWERS: dict[str, list[dict]] = {
    "warfarin 5 mg by mouth daily": [_SUPPORTED],
    "acetaminophen 1500 mg by mouth every 4 hours": [
        {
            "claimType": "dose_range",
            "verdict": "contradicted",
            "severity": "moderate",
            "explanation": "Stub answer: 9000 mg a day exceeds the stated maximum of 4000 mg "
            "in 24 hours.",
            "citation": _MONOGRAPH,
        },
        {**_SUPPORTED, "claimType": "route"},
    ],
    "pravastatin 40 mg by mouth daily": [
        {
            "claimType": "dose_range",
            "verdict": "abstain",
            "severity": "none",
            "explanation": "Stub answer: no dose_range rule covers this drug; abstaining.",
            "citation": None,
        }
    ],
    "warfarin 5 mb by mouth daily": [
        {
            "claimType": "dose_range",
            "verdict": "unreadable",
            "severity": "none",
            "explanation": "Stub answer: the dose unit cannot be read.",
            "citation": None,
            "unreadableFacets": [
                {"facet": "unit", "value": "mb", "reason": "'mb' is not a recognised dose unit"}
            ],
        }
    ],
}
QUOTA_ORDER = "stub quota used up"


def answer(orders: list[str]) -> tuple[int, dict]:
    """(HTTP status, body) for one request's orders or claim texts."""
    if QUOTA_ORDER in orders:
        return 429, {"error": {"code": "quota", "message": "Stub: the monthly quota is used up."}}
    if not all(order in ANSWERS for order in orders):
        return 422, {"error": {"code": "stub", "message": "Stub: this order has no answer."}}
    rows = [{"rawText": o, "drug": o.split()[0], **row} for o in orders for row in ANSWERS[o]]
    verdicts = [row["verdict"] for row in rows]
    names = ("supported", "contradicted", "abstain", "unreadable")
    return 201, {
        "runId": str(uuid.uuid5(uuid.NAMESPACE_URL, "\n".join(orders))),
        "aggregate": {"total": len(rows), **{name: verdicts.count(name) for name in names}},
        "verdicts": rows,
        "kgVersion": "kg-stub",
        "checksVersion": 1,
    }


class Handler(http.server.BaseHTTPRequestHandler):
    log: Path | None = None

    def _send(self, status: int, body: dict) -> None:
        if self.log:
            with self.log.open("a", encoding="utf-8") as file:
                file.write(f"{self.command} {self.path}\n")
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._send(404, {"error": {"code": "not_found", "message": "Stub: not served."}})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if self.path == "/v1/verifications/orders":
            self._send(*answer(body["orders"]))
        elif self.path == "/v1/verifications":
            self._send(*answer([claim["rawText"] for claim in body["assertions"]]))
        else:
            self.do_GET()

    def log_message(self, *args) -> None:
        pass


def serve(log: Path | None = None) -> http.server.ThreadingHTTPServer:
    """A stub on a free port, not yet serving."""
    handler = type("LoggedHandler", (Handler,), {"log": log})
    return http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url-file", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    server = serve(args.log)
    args.url_file.write_text(f"http://127.0.0.1:{server.server_address[1]}\n", encoding="utf-8")
    server.serve_forever()


if __name__ == "__main__":
    main()
