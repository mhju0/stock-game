"""Historical data ingestion, coverage verification and window promotion.

Runs outside the API worker. Every write needs --apply and an explicit
--database-url; without --apply, ingest validates the file against the database
and reports what it would write. Needs the 005 and 006 migrations.

    ingest_history.py ingest MANIFEST [--daily] [--apply --database-url URL]
    ingest_history.py verify SPEC [--database-url URL] [--report-out FILE]
    ingest_history.py promote SPEC --report-sha256 SHA --promoted-by NAME --apply --database-url URL
    ingest_history.py revoke WINDOW_ID --apply --database-url URL
    ingest_history.py status [--database-url URL]

Rerunning ingest on an interrupted manifest resumes after its last committed
chunk; rerunning a committed manifest changes nothing. Exit status: 0 success,
1 rejected or not qualified, 2 usage or source error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services import history_ingestion as hi  # noqa: E402


def _engine(args: argparse.Namespace, write: bool):
    url = args.database_url
    if write and not url:
        raise hi.IngestionError("writes need an explicit --database-url")
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise hi.IngestionError("set --database-url or DATABASE_URL")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return create_engine(make_url(url))


def _print(value) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def _load_spec(path: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise hi.IngestionError(f"cannot read spec {path}: {exc}") from None


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", help="Required for writes; reads fall back to DATABASE_URL.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Validate and (with --apply) write one source file.")
    p_ingest.add_argument("manifest")
    p_ingest.add_argument("--daily", action="store_true", help="Append after the committed coverage, no gap.")
    p_ingest.add_argument("--apply", action="store_true")
    p_ingest.add_argument("--chunk-size", type=int, default=500)

    p_verify = sub.add_parser("verify", help="Check coverage for a spec; read-only.")
    p_verify.add_argument("spec")
    p_verify.add_argument("--report-out", help="Write the full report JSON here.")

    p_promote = sub.add_parser("promote", help="Promote a verified range to a playable window.")
    p_promote.add_argument("spec")
    p_promote.add_argument("--report-sha256", required=True, help="The sha256 of the reviewed verify report.")
    p_promote.add_argument("--promoted-by", required=True)
    p_promote.add_argument("--apply", action="store_true")

    p_revoke = sub.add_parser("revoke", help="Withdraw a promoted window.")
    p_revoke.add_argument("window_id", type=int)
    p_revoke.add_argument("--apply", action="store_true")

    sub.add_parser("status", help="List batches and windows.")
    args = parser.parse_args(argv)

    try:
        if args.command == "ingest":
            engine = _engine(args, write=args.apply)
            result = hi.ingest(engine, args.manifest, mode="daily" if args.daily else "backfill",
                               apply=args.apply, chunk_size=args.chunk_size)
            _print(result.__dict__)
            return 1 if result.status == "rejected" else 0
        if args.command == "verify":
            engine = _engine(args, write=False)
            spec = hi.parse_spec(_load_spec(args.spec))
            with engine.connect() as conn:
                report = hi.verify_coverage(conn, spec)
            if args.report_out:
                Path(args.report_out).write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
            _print({key: report[key] for key in ("qualified", "sha256", "game_days", "passing_runs",
                                                  "earliest_start_ending_at_end", "spec_problems")}
                   | {"issues": report["issues"][:50], "issue_count": len(report["issues"])})
            return 0 if report["qualified"] else 1
        if args.command == "promote":
            if not args.apply:
                raise hi.IngestionError("promote writes; add --apply after reviewing the verify report")
            _print(hi.promote(_engine(args, write=True), _load_spec(args.spec),
                              report_sha256=args.report_sha256, promoted_by=args.promoted_by))
            return 0
        if args.command == "revoke":
            if not args.apply:
                raise hi.IngestionError("revoke writes; add --apply")
            hi.revoke(_engine(args, write=True), args.window_id)
            _print({"revoked": args.window_id})
            return 0
        with _engine(args, write=False).connect() as conn:
            _print(hi.status(conn))
        return 0
    except hi.IngestionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(run())
