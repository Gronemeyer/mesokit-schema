"""``mesokit``: the suite's own commands.

    mesokit doctor                 installed suite versions; names any with the wrong major
    mesokit describe PATH [--json] what is in an experiment, session, .nwb or dataset folder
    mesokit api MODULE... [--out FILE | --check FILE]
                                   API.md from docstrings (CI checks it is current)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

__all__ = ["main"]


def _doctor(_args) -> int:
    from mesokit_schema.compat import MAJOR, installed_versions

    rows = installed_versions()
    print(f"suite major {MAJOR} (mesokit-schema, mesomap, datakit, mesofield must share it)")
    for row in rows:
        print(f"  {row.name:<15} {row.version or '-':<14} {'ok' if row.ok else 'WRONG MAJOR'}  {row.note}")
    bad = [r for r in rows if not r.ok]
    if bad:
        print("fix: " + "; ".join(r.note for r in bad))
        return 1
    return 0


def _describe(args) -> int:
    from mesokit_schema.summary import describe, describe_data

    try:
        if args.json:
            print(json.dumps(describe_data(args.path), indent=2, default=str))
        else:
            print(describe(args.path))
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def _api(args) -> int:
    from mesokit_schema.apidoc import api_markdown

    text = api_markdown(args.modules)
    if args.check:
        current = Path(args.check).read_text(encoding="utf-8") if Path(args.check).is_file() else ""
        if current != text:
            print(f"{args.check} is out of date. Regenerate it with:\n"
                  f"  mesokit api {' '.join(args.modules)} --out {args.check}", file=sys.stderr)
            return 1
        print(f"{args.check} is current")
        return 0
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
        return 0
    sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mesokit", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="installed suite versions; names any with the wrong major").set_defaults(func=_doctor)

    describe = sub.add_parser("describe", help="summarize an experiment, session, .nwb or dataset folder")
    describe.add_argument("path", type=Path)
    describe.add_argument("--json", action="store_true", help="the same facts as JSON")
    describe.set_defaults(func=_describe)

    api = sub.add_parser("api", help="write or check API.md from docstrings")
    api.add_argument("modules", nargs="+", help="dotted module names, e.g. mesokit_schema mesokit_schema.datasets")
    group = api.add_mutually_exclusive_group()
    group.add_argument("--out", help="write the markdown to this file")
    group.add_argument("--check", help="exit 1 when this file differs from the generated text")
    api.set_defaults(func=_api)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
