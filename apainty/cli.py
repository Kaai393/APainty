"""No network, no REPL prompts. Stdout belongs to the caller."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .runtime import Project
from .syntax import MAX_INPUT, PaintError, argv, require


def respond(reply: dict, machine: bool) -> None:
    if machine:
        print(
            json.dumps(reply, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
            flush=True,
        )
        return
    if not reply["ok"]:
        err = reply["error"]
        where = f"line {err['line']}: " if "line" in err else ""
        print(f"ERROR {where}{err['message']}", file=sys.stderr)
        if "usage" in err:
            print("usage:", err["usage"], file=sys.stderr)
        return
    if "revision" in reply:
        print(
            "dry run" if reply["dry_run"] else "trial" if reply["trial"] else "ok",
            f"r{reply['revision']}",
            end=" ",
        )
    for row in reply["results"]:
        print(json.dumps(row, ensure_ascii=False, indent=2 if "op" not in row else None))


def request(project: Project, payload: Any) -> dict:
    require(
        isinstance(payload, dict)
        and not set(payload)
        - {"id", "script", "commands", "label", "dry_run", "trial", "brief", "expect"},
        "Keys: id, script or commands, label, dry_run, trial, brief, expect",
    )
    require(("script" in payload) != ("commands" in payload), "Provide either script or commands")
    return project.run(
        payload.get("script", payload.get("commands")),
        expect=payload.get("expect"),
        dry_run=payload.get("dry_run", False),
        trial=payload.get("trial", False),
        brief=payload.get("brief", False),
        label=payload.get("label", ""),
    )


def serve(project: Project) -> int:
    for line in sys.stdin:
        request_id = None
        try:
            require(len(line) <= MAX_INPUT, "Request too large", "limit")
            payload = json.loads(line)
            if isinstance(payload, dict):
                require(
                    payload.get("id") is None or isinstance(payload.get("id"), (str, int)),
                    "id must be string or integer",
                )
                request_id = payload.get("id")
            reply = request(project, payload)
        except (ValueError, RecursionError):
            reply = {
                "ok": False,
                "error": {"code": "bad_json", "message": "Expected one JSON object per line"},
            }
        except PaintError as exc:
            reply = {"ok": False, "error": exc.as_dict()}
        except Exception as exc:
            if os.getenv("APAINTY_DEBUG"):
                raise
            reply = {
                "ok": False,
                "error": {
                    "code": "internal",
                    "message": f"Unexpected {type(exc).__name__}; run with APAINTY_DEBUG=1",
                },
            }
        respond({"id": request_id, **reply}, True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="apainty",
        description="Local raster painting CLI. Use help COMMAND or schema for details.",
    )
    parser.add_argument("-p", "--project", default=os.getenv("APAINTY_PROJECT", ".apainty"))
    parser.add_argument("-c", metavar="SCRIPT")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--dry-run", action="store_true", help="validate and render in memory, suppress all outputs"
    )
    parser.add_argument(
        "--trial",
        action="store_true",
        help="publish requested proofs and exports without saving project edits",
    )
    parser.add_argument(
        "--brief", action="store_true", help="omit repetitive mark receipts from batches"
    )
    parser.add_argument("--expect", type=int, metavar="REV")
    parser.add_argument("--label", default="")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("tokens", nargs=argparse.REMAINDER)
    ns = parser.parse_args()
    try:
        project = Project(ns.project)
        flags = dict(
            expect=ns.expect, dry_run=ns.dry_run, trial=ns.trial, brief=ns.brief, label=ns.label
        )
        if ns.c is not None:
            require(not ns.tokens, "Pass one quoted script after -c")
            result = project.run(ns.c, **flags)
        elif ns.tokens[:1] == ["run"]:
            require(len(ns.tokens) == 2, "Usage: run FILE or run -")
            if ns.tokens[1] == "-":
                script = sys.stdin.read(MAX_INPUT + 1)
            else:
                with Path(ns.tokens[1]).open(encoding="utf-8-sig") as f:
                    script = f.read(MAX_INPUT + 1)
            result = project.run(script, **flags)
        elif ns.tokens[:1] == ["serve"]:
            require(
                len(ns.tokens) == 1
                and not ns.dry_run
                and not ns.trial
                and not ns.brief
                and ns.expect is None
                and not ns.label,
                "Set dry_run, trial, brief, expect and label per request",
            )
            return serve(project)
        else:
            result = project.run_calls(
                [argv(["version"] if ns.version else ns.tokens or ["help"])], **flags
            )
        respond(result, ns.json)
        return 0
    except PaintError as exc:
        respond({"ok": False, "error": exc.as_dict()}, ns.json)
        return 3 if exc.code in ("busy", "conflict") else 2
    except (OSError, UnicodeError) as exc:
        respond({"ok": False, "error": {"code": "io", "message": str(exc)}}, ns.json)
        return 2
    except Exception as exc:
        if os.getenv("APAINTY_DEBUG"):
            raise
        respond(
            {
                "ok": False,
                "error": {
                    "code": "internal",
                    "message": f"Unexpected {type(exc).__name__}; run with APAINTY_DEBUG=1",
                },
            },
            ns.json,
        )
        return 1
