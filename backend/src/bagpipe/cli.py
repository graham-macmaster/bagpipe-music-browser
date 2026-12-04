"""`bagpipe` command line."""

import argparse
import getpass
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import anthropic
import httpx
import uvicorn
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.api.network import lan_hosts
from bagpipe.extraction.analyze import PageAnalyzer
from bagpipe.extraction.books import SourceHint
from bagpipe.extraction.cost import estimate_cost
from bagpipe.extraction.ingest import IngestError, count_pages
from bagpipe.extraction.pipeline import Analyzer, BudgetExceeded, run_pipeline
from bagpipe.extraction.reader import ClaudeReader
from bagpipe.extraction.split import write_outputs
from bagpipe.library.access import has_passcode, set_passcode
from bagpipe.library.backup import restore
from bagpipe.library.db import database_url, local_user, make_engine, migrate
from bagpipe.library.load import LoadError, load_output
from bagpipe.library.models import StorageConnection
from bagpipe.storage.autobackup import latest_backup, save_backup
from bagpipe.storage.base import StorageError
from bagpipe.storage.check import check_reading, serve_picker
from bagpipe.storage.config import ConfigError, google_client
from bagpipe.storage.connection import connected_storage, connected_tokens
from bagpipe.storage.google import GoogleDrive
from bagpipe.storage.push import push

_NO_CREDENTIALS = "Could not resolve authentication method"


def make_analyzer() -> Analyzer:
    return PageAnalyzer(anthropic.Anthropic())


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bagpipe", description="Index bagpipe music.")
    commands = parser.add_subparsers(dest="command", required=True)
    extract = commands.add_parser("extract", help="split scans into one PDF per tune")
    extract.add_argument("sources", nargs="+", type=Path, help="PDFs, images or folders")
    extract.add_argument("--out", required=True, type=Path, help="output folder")
    extract.add_argument(
        "--hint",
        choices=[h.value for h in SourceHint],
        default=SourceHint.AUTO.value,
        help="what the sources are: a whole book, some pages of one, or loose sheets",
    )
    extract.add_argument("--book-title", help="put every page in this book")
    extract.add_argument("--budget", type=float, default=10.0, help="spending cap in USD")
    extract.add_argument("--yes", action="store_true", help="do not ask before spending")
    load = commands.add_parser("load", help="add an extract output folder to the library")
    load.add_argument("folder", type=Path, help="the --out folder of an extract run")
    load.add_argument(
        "--replace",
        action="store_true",
        help="remove tunes of files the folder no longer holds",
    )
    serve = commands.add_parser("serve", help="serve the web app")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument(
        "--lan", action="store_true", help="also serve your home network, behind the passcode"
    )
    commands.add_parser("passcode", help="set the passcode that `serve --lan` asks for")
    drive = commands.add_parser("drive", help="work with the connected Google Drive")
    actions = drive.add_subparsers(dest="action", required=True)
    check = actions.add_parser("check", help="check that Drive behaves as Bagpipe assumes")
    check.add_argument("--picker", action="store_true", help="check the file picker instead")
    check.add_argument("--port", type=int, default=8000, help="port for the picker page")
    upload = actions.add_parser("push", help="copy the library's files into Drive")
    upload.add_argument(
        "--sources",
        nargs="+",
        type=Path,
        default=[],
        help="folders or files holding the original scans",
    )
    actions.add_parser("backup", help="save the library's details to Drive now")
    back = commands.add_parser("restore", help="fill an empty library from a backup")
    back.add_argument("--file", type=Path, help="a backup file (default: the newest in Drive)")
    back.add_argument("--name", help="the name of a particular backup in Drive")
    return parser


def _confirmed() -> bool:
    try:
        return input("Proceed? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _fail(message: str) -> int:
    print(f"bagpipe: {' '.join(message.split())}", file=sys.stderr)
    return 2


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _extract(args: argparse.Namespace) -> int:
    pages = count_pages(args.sources)
    print(
        f"{_count(pages, 'page')}, estimated cost ${estimate_cost(pages):.2f} "
        f"(budget ${args.budget:.2f})"
    )
    if not args.yes and not _confirmed():
        return 1
    index = run_pipeline(
        args.sources,
        args.out / ".work",
        make_analyzer(),
        hint=SourceHint(args.hint),
        book_title=args.book_title,
        budget_usd=args.budget,
        progress=print,
    )
    index = write_outputs(index, args.out)
    failed = [r for r in index.pages if r.error]
    for r in failed:
        print(f"Page {r.page.seq} ({r.page.source_name}) failed: {r.error}")
    print(
        f"{_count(len(index.tunes), 'tune')}, {_count(len(failed), 'page')} failed, "
        f"cost ${index.cost_usd:.2f}"
    )
    print(f"Wrote {args.out / 'index.json'}")
    return 3 if failed else 0


def _back_up(session: Session, user: int) -> None:
    """After a change from the command line, if Drive is connected."""
    if session.get(StorageConnection, user) is None:
        return
    try:
        save_backup(session, user, connected_storage(session, user))
    except (StorageError, ConfigError) as error:
        print(f"bagpipe: not backed up to Drive: {error}", file=sys.stderr)


def _load(args: argparse.Namespace) -> int:
    url = database_url()
    try:
        migrate(url)
        engine = make_engine(url)
        try:
            with Session(engine) as session, session.begin():
                user = local_user(session)
                report = load_output(session, user, args.folder, replace=args.replace)
            with Session(engine) as session:
                _back_up(session, user)
        finally:
            engine.dispose()
    except LoadError as error:
        return _fail(str(error))
    except OperationalError:
        return _fail("cannot reach the database; is `docker compose up -d` running?")
    print(
        f"{report.added} added, {report.updated} updated, "
        f"{report.kept} kept, {report.removed} removed"
    )
    return 0


def _reader() -> ClaudeReader:
    """Without credentials the app still serves; adding music says what is missing."""
    return ClaudeReader(anthropic.Anthropic())


def _serve(args: argparse.Namespace) -> int:
    url = database_url()
    try:
        migrate(url)
        engine = make_engine(url)
        if args.lan:
            with Session(engine) as session, session.begin():
                protected = has_passcode(session, local_user(session))
            if not protected:
                engine.dispose()
                return _fail("set a passcode first with `bagpipe passcode`")
            _, hosts = lan_hosts()
            app = create_app(engine, require_passcode=True, hosts=hosts, reader=_reader())
        else:
            app = create_app(engine, reader=_reader())
    except OperationalError:
        return _fail("cannot reach the database; is `docker compose up -d` running?")
    if args.lan:
        print("On other devices on this network, open:")
        for host in hosts:
            if host not in ("localhost", "127.0.0.1"):
                print(f"  http://{host}:{args.port}")
        print("The connection is not encrypted; use this only on a network you trust.", flush=True)
    # Without a passcode, never listen beyond this machine.
    uvicorn.run(app, host="0.0.0.0" if args.lan else "127.0.0.1", port=args.port)
    return 0


def _passcode() -> int:
    url = database_url()
    first = getpass.getpass("New passcode: ")
    if getpass.getpass("Again: ") != first:
        return _fail("the two passcodes differ; nothing changed")
    try:
        migrate(url)
        engine = make_engine(url)
        try:
            with Session(engine) as session, session.begin():
                set_passcode(session, local_user(session), first)
        finally:
            engine.dispose()
    except ValueError as error:
        return _fail(str(error))
    except OperationalError:
        return _fail("cannot reach the database; is `docker compose up -d` running?")
    print("Passcode set. Devices signed in with an earlier one are signed out.")
    return 0


def _drive_check(args: argparse.Namespace, session: Session, user: int) -> int:
    with httpx.Client(timeout=60) as http:
        tokens = connected_tokens(session, user, http)
        storage = GoogleDrive(http, tokens)
        row = session.get(StorageConnection, user)
        assert row is not None
        days = session.scalar(select(func.localtimestamp() - row.connected_at))
        print(f"Connected {days.days if days else 0} days ago.")
        if args.picker:
            client = google_client()
            assert client is not None

            def opened(url: str) -> None:
                print(f"Open this on this computer (Ctrl-C to give up):\n  {url}", flush=True)

            passed = serve_picker(
                client, tokens.access(), storage, port=args.port, say=print, opened=opened
            )
        else:

            def wait() -> None:
                input("Press Return when done...")

            passed = check_reading(storage, wait=wait, say=print)
    return 0 if passed else 3


def _drive_push(args: argparse.Namespace, session: Session, user: int) -> int:
    for path in args.sources:
        if not path.exists():
            return _fail(f"{path}: no such file or folder")
    storage = connected_storage(session, user)
    engine = session.get_bind()
    report = push(lambda: Session(engine), user, storage, args.sources)
    for name in report.missing_sources:
        print(f"Original not found: {name}")
    for name in report.failed:
        print(f"File no longer on this computer, not uploaded: {name}")
    _back_up(session, user)
    print(
        f"{report.uploaded} uploaded, {report.unchanged} already there, "
        f"{len(report.missing_sources) + len(report.failed)} missing"
    )
    return 3 if report.missing_sources or report.failed else 0


def _drive(args: argparse.Namespace) -> int:
    url = database_url()
    try:
        migrate(url)
        engine = make_engine(url)
        try:
            with Session(engine) as session:
                user = local_user(session)
                session.commit()
                if args.action == "backup":
                    saved = save_backup(session, user, connected_storage(session, user))
                    print("Backed up to Drive." if saved else "Nothing to back up yet.")
                    return 0
                run = _drive_push if args.action == "push" else _drive_check
                return run(args, session, user)
        finally:
            engine.dispose()
    except (StorageError, ConfigError) as error:
        return _fail(str(error))
    except OperationalError:
        return _fail("cannot reach the database; is `docker compose up -d` running?")
    except (KeyboardInterrupt, EOFError):
        return 1
    except OSError as error:
        return _fail(f"{error}; is `bagpipe serve` still using the port?")


def _restore(args: argparse.Namespace) -> int:
    url = database_url()
    try:
        migrate(url)
        engine = make_engine(url)
        try:
            with Session(engine) as session, session.begin(), TemporaryDirectory() as temporary:
                user = local_user(session)
                path = args.file
                if path is None:
                    path = Path(temporary) / "backup.json"
                    name = latest_backup(connected_storage(session, user), path, args.name)
                    if name is None:
                        return _fail("there is no backup in Drive")
                    print(f"Restoring {name}")
                restore(session, user, json.loads(path.read_text(encoding="utf-8")))
        finally:
            engine.dispose()
    except (StorageError, ConfigError, OSError, ValueError) as error:
        return _fail(str(error))
    except OperationalError:
        return _fail("cannot reach the database; is `docker compose up -d` running?")
    print("Restored. Set the passcode again if you use `serve --lan`.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "load":
            return _load(args)
        if args.command == "serve":
            return _serve(args)
        if args.command == "passcode":
            return _passcode()
        if args.command == "drive":
            return _drive(args)
        if args.command == "restore":
            return _restore(args)
        return _extract(args)
    except (IngestError, BudgetExceeded) as error:
        return _fail(str(error))
    except anthropic.AnthropicError as error:
        return _fail(f"Claude API: {error}")
    except TypeError as error:
        if _NO_CREDENTIALS not in str(error):
            raise
        return _fail("no Claude credentials; run `ant auth login` or set ANTHROPIC_API_KEY")


if __name__ == "__main__":
    sys.exit(main())
