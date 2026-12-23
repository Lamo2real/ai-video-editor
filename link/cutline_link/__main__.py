"""Command line: pair, run, status, unpair. The desktop app uses the same commands."""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import platform
import re
import sys

from . import __version__, config
from .cloud import Cloud, server_origin
from .errors import CloudError, LinkError, Offline, Unauthorized
from .resolve_app import ResolveApp
from .worker import Worker

NOT_PAIRED = 3    # the desktop app stops restarting the helper on this one
ALREADY_RUNNING = 4


def fail(message: str, code: int = 1) -> int:
    print(message, file=sys.stderr)
    return code


def start_log() -> None:
    """The desktop app throws away what `run` prints, so problems also go to a small file."""
    log = logging.getLogger("cutline")
    log.setLevel(logging.INFO)
    form = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file = logging.handlers.RotatingFileHandler(config.folder() / "link.log", maxBytes=500_000, backupCount=2,
                                                encoding="utf-8")
    for handler in (file, logging.StreamHandler()):
        handler.setFormatter(form)
        log.addHandler(handler)


def pair(code: str, server: str) -> int:
    clean = re.sub(r"[\s-]", "", code).upper()
    if not re.fullmatch(r"[A-Z2-9]{8}", clean):
        return fail("That code is not right. It looks like ABCD-EFGH.")
    try:
        origin = server_origin(server)
    except CloudError:
        return fail("The server address must start with https://.")
    body = {"code": clean, "machine": (platform.node() or "This computer")[:80], "os": config.os_name(),
            "version": __version__}
    try:
        # Once only: the code works one time, and a repeat would hide what really happened.
        token = Cloud(origin).post("pair", body).get("token")
    except (CloudError, Unauthorized):
        return fail("That code did not work. It may be older than 10 minutes. Get a new code in Cutline.")
    except Offline:
        return fail("Cutline could not be reached. Check the internet connection, then try again.")
    if not isinstance(token, str) or not token:
        return fail("Cutline gave an answer this helper does not understand. Update it, then try again.")
    config.save(origin, token)
    print("This computer is connected to Cutline.")
    return 0


def run(app=None, pause: float = 1.0) -> int:
    link = config.load()
    if not link:
        return fail("This computer is not connected to Cutline. Get a code in Cutline and use it to connect.",
                    NOT_PAIRED)
    lock = config.RunLock()
    if not lock.acquire():
        return fail("Cutline Link is already running on this computer.", ALREADY_RUNNING)
    start_log()
    log = logging.getLogger("cutline")
    log.info("Cutline Link %s started (Python %s)", __version__, platform.python_version())
    try:
        while True:
            try:
                Worker(Cloud(link["server"], link["token"], pause), app or ResolveApp()).run()
                break
            except Unauthorized:
                old, link = link, config.load()
                if link and link["token"] != old["token"]:
                    log.info("This computer was connected again")  # `pair` ran while this one was working
                    continue
                config.forget(old["token"])
                log.info("This computer was disconnected in Cutline")
                return fail("This computer was disconnected in Cutline. Get a new code to connect it again.",
                            NOT_PAIRED)
    except KeyboardInterrupt:
        pass
    finally:
        lock.release()
    return 0


def status() -> int:
    link = config.load()
    lock = config.RunLock()
    running = not lock.acquire()
    lock.release()
    print(json.dumps({"version": __version__, "paired": bool(link), "server": link["server"] if link else None,
                      "running": running, "resolve": ResolveApp().state()}, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="cutline-link", description="Lets Cutline edit videos in DaVinci Resolve "
                                                                      "Studio on this computer.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("pair", help="connect this computer with a code from Cutline, then start")
    p.add_argument("code")
    p.add_argument("--server", default=config.DEFAULT_SERVER)
    p.add_argument("--no-run", action="store_true", help="only connect")
    commands.add_parser("run", help="wait for videos and make them")
    commands.add_parser("status", help="show the connection as JSON")
    commands.add_parser("unpair", help="forget the connection on this computer")
    args = parser.parse_args(argv)
    try:
        if args.command == "pair":
            code = pair(args.code, args.server)
            if code or args.no_run:
                return code
            code = run()
            # The helper that is already running takes over the new connection by itself.
            return 0 if code == ALREADY_RUNNING else code
        if args.command == "run":
            return run()
        if args.command == "status":
            return status()
        config.forget()
        print("This computer is no longer connected. Also press Disconnect in Cutline.")
        return 0
    except LinkError as e:
        return fail(str(e))
    except OSError as e:
        return fail(f"Cutline Link could not use its folder on this computer ({type(e).__name__}).")


if __name__ == "__main__":
    sys.exit(main())
