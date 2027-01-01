"""Audit, stage and publish reviewed catalog data or verify a backup."""
import argparse
import json
import shutil
import sqlite3
import webbrowser
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.catalog.common import ROOT, WORKSPACE, website, published_dir, write_json
from scripts.review.audit import findings, summary
from scripts.publication.exchange import csv_export, csv_preview, publish, pull_request, stage
from scripts.catalog.store import connection, database, latest, verify_backup


def audit(root):
    with connection(database(root), readonly=True) as db:
        db.execute("BEGIN")
        rows = latest(db)

        def history(key):
            result = db.execute("SELECT payload FROM workspace WHERE key=?", ("history/"+key+".json",)).fetchone()
            return json.loads(result[0])

        issues = findings(rows, version=history)
    return dict(workspace="v2", courses=len(rows["courses"]), sessions=len(rows["sessions"]),
                documents=len(rows.get("history", [])), issues=issues, **summary(issues))


def serve(report, port, *, browser=True):
    page = (ROOT / "review/audit.html").read_text(encoding="utf-8")
    page = page.replace("__REPORT__", json.dumps(report, ensure_ascii=True).replace("<", "\\u003c")).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/" or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(page)

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True)
        if browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def preview(folder, port):
    """Serve only public assets and the staged display records on loopback."""
    from hvkurs_public.catalog import ASSETS, read_catalog

    site = website() / "site"
    with TemporaryDirectory() as temp:
        for name in ASSETS:
            shutil.copyfile(site / name, Path(temp) / name)
        write_json(Path(temp) / "catalog.json", read_catalog(folder))
        handler = partial(SimpleHTTPRequestHandler, directory=temp)
        with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
            print(f"http://127.0.0.1:{server.server_port}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch", help="Load and validate the published website snapshot")
    preview_cmd = commands.add_parser("preview", help="Preview the staged export")
    preview_cmd.add_argument("--port", type=int, default=8000)
    pr = commands.add_parser("pr", help="Push staged catalog data to a new branch and open a GitHub pull request")
    pr.add_argument("--replace", action="store_true", help="Confirm replacement from an --empty workspace")
    review = commands.add_parser("audit")
    review.add_argument("--serve", action="store_true")
    review.add_argument("--no-browser", action="store_true")
    review.add_argument("--port", type=int, default=8766)
    commands.add_parser("export", help="Stage public JSON in reports/v2 for preview")
    publish_cmd = commands.add_parser("publish", help="Update the three website data/ files with the staged revision")
    publish_cmd.add_argument("--replace", action="store_true", help="Confirm first publication from an --empty workspace")
    for cmd in ("csv-export", "csv-preview", "verify-backup"):
        commands.add_parser(cmd).add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "fetch":
            result = dict(website=str(published_dir(WORKSPACE).parent))
        elif args.command == "preview":
            return preview(WORKSPACE / "reports/v2", args.port)
        elif args.command == "pr":
            result = pull_request(WORKSPACE, replace=args.replace)
        elif args.command == "audit":
            result = audit(WORKSPACE)
            if args.serve:
                return serve(result, args.port, browser=not args.no_browser)
        elif args.command == "verify-backup":
            with TemporaryDirectory() as tmp:
                pair = verify_backup(args.path, Path(tmp) / "restored.sqlite3")
                result = {"verified":True, "counts":[len(records) for records in pair or ()]}
        elif args.command == "export":
            result = stage(WORKSPACE)
        elif args.command == "publish":
            result = publish(WORKSPACE, replace=args.replace)
        else:
            result = (csv_preview if args.command == "csv-preview" else csv_export)(WORKSPACE, args.path)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (OSError, sqlite3.Error, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
