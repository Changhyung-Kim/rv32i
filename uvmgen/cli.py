"""Command line front end for the UVM template generator."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from typing import List, Optional, Sequence

from . import __version__
from .config import ConfigError, Project, load_config
from .generator import TEMPLATE_DIR, Generator

STARTER_CONFIG = """\
# uvmgen project description.
#   uvmgen gen -c {name}.yaml -o tb
project: {name}

clock: clk
reset: rst_n
reset_active_low: true
clock_period_ns: 10

scoreboard: true
coverage: true
virtual_sequencer: true

tests:
  - sanity
  - random

agents:
  - name: bus
    desc: example agent -- rename it and describe your real protocol
    role: master          # master drives the "out" signals, slave the "in" ones
    active: true
    coverage: true
    signals:
      - {{name: req,   width: 1,  dir: out, desc: request valid}}
      - {{name: gnt,   width: 1,  dir: in,  desc: request accepted}}
      - {{name: addr,  width: 32, dir: out}}
      - {{name: wdata, width: 32, dir: out}}
      - {{name: we,    width: 1,  dir: out, desc: write enable}}
      - {{name: rdata, width: 32, dir: in}}

# Optional: instantiate the DUT in the testbench top.
#   stub: true also writes tb/<module>_stub.sv -- a placeholder design with a
#   matching port list, so the testbench runs before the RTL exists.  Without a
#   connections map the stub is wired by signal name.
# dut:
#   module: {name}_top
#   instance: dut
#   stub: true
#   parameters:
#     RESET_ADDR: "32'h0000_0000"
#   connections:
#     clk_i: clk
#     rst_ni: rst_n
#     req_o: bus_if.req
"""


def _add_config_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-c", "--config", required=True,
        help="project description (.yaml, .yml or .json)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uvmgen",
        description="Generate a complete UVM testbench skeleton from a short "
                    "YAML description of the interfaces.",
    )
    parser.add_argument("--version", action="version", version=f"uvmgen {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("gen", help="generate the testbench")
    _add_config_arg(gen)
    gen.add_argument("-o", "--output", default="tb", help="output directory (default: tb)")
    gen.add_argument("-f", "--force", action="store_true",
                     help="overwrite files that already exist")
    gen.add_argument("-n", "--dry-run", action="store_true",
                     help="report what would be written without touching the disk")
    gen.add_argument("--backup", action="store_true",
                     help="with --force, keep a .bak copy of every overwritten file")
    gen.add_argument("--template-dir", default=TEMPLATE_DIR,
                     help="use a customised template directory")
    gen.add_argument("-q", "--quiet", action="store_true", help="only report problems")

    init = sub.add_parser("init", help="write a starter project description")
    init.add_argument("-o", "--output", default="uvmgen.yaml",
                      help="config file to create (default: uvmgen.yaml)")
    init.add_argument("-p", "--project", default="my_ip", help="project name")
    init.add_argument("-f", "--force", action="store_true", help="overwrite an existing file")

    plan = sub.add_parser("list", help="list the files that would be generated")
    _add_config_arg(plan)
    plan.add_argument("--template-dir", default=TEMPLATE_DIR)

    check = sub.add_parser("check", help="validate a project description")
    _add_config_arg(check)

    dump = sub.add_parser("dump-templates",
                          help="copy the built-in templates so they can be customised")
    dump.add_argument("-o", "--output", default="uvmgen_templates",
                      help="directory to copy the templates into")
    dump.add_argument("-f", "--force", action="store_true",
                      help="overwrite an existing directory")
    return parser


def _load(path: str) -> Project:
    return load_config(path)


def _cmd_gen(args: argparse.Namespace) -> int:
    project = _load(args.config)
    generator = Generator(project, template_dir=args.template_dir)
    files = generator.write(args.output, force=args.force, dry_run=args.dry_run,
                            backup=args.backup)

    written = [f for f in files if f.written]
    skipped = [f for f in files if f.status == "skipped"]
    unchanged = [f for f in files if f.status == "unchanged"]

    if not args.quiet:
        verb = "would write" if args.dry_run else "wrote"
        for item in files:
            if item.status == "skipped":
                continue
            mark = {"new": "+", "overwritten": "~", "unchanged": "="}[item.status]
            print(f"  {mark} {os.path.join(args.output, item.path)}")
        print(f"{verb} {len(written)} file(s), {len(unchanged)} unchanged"
              + (f", {len(skipped)} skipped" if skipped else ""))
    if skipped:
        print(f"{len(skipped)} file(s) already exist and were kept "
              f"(use --force to overwrite):", file=sys.stderr)
        for item in skipped:
            print(f"  ! {os.path.join(args.output, item.path)}", file=sys.stderr)
    if not args.quiet and written and not args.dry_run:
        print(f"\nNext: cd {args.output} && make TEST={project.tests[0] if project.tests else 'base'}")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    if os.path.exists(args.output) and not args.force:
        print(f"uvmgen: {args.output} already exists (use --force to overwrite)",
              file=sys.stderr)
        return 1
    with open(args.output, "w", encoding="utf-8") as handle:
        handle.write(STARTER_CONFIG.format(name=args.project))
    print(f"wrote {args.output}")
    print(f"Next: uvmgen gen -c {args.output} -o tb")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    project = _load(args.config)
    for item in Generator(project, template_dir=args.template_dir).render_all():
        print(item.path)
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    project = _load(args.config)
    agents = ", ".join(
        f"{a.name}({a.role}, {'active' if a.active else 'passive'}, "
        f"{len(a.signals)} signals)" for a in project.agents
    )
    print(f"ok: project '{project.name}' with {len(project.agents)} agent(s): {agents}")
    print(f"    tests: {', '.join(project.tests) if project.tests else '(none)'}")
    return 0


def _cmd_dump_templates(args: argparse.Namespace) -> int:
    if os.path.exists(args.output):
        if not args.force:
            print(f"uvmgen: {args.output} already exists (use --force)", file=sys.stderr)
            return 1
        shutil.rmtree(args.output)
    shutil.copytree(TEMPLATE_DIR, args.output)
    print(f"copied the built-in templates into {args.output}")
    print(f"Next: uvmgen gen -c <config> --template-dir {args.output}")
    return 0


_COMMANDS = {
    "gen": _cmd_gen,
    "init": _cmd_init,
    "list": _cmd_list,
    "check": _cmd_check,
    "dump-templates": _cmd_dump_templates,
}


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _COMMANDS[args.command](args)
    except ConfigError as exc:
        print(f"uvmgen: {exc}", file=sys.stderr)
        return 2
    except (FileNotFoundError, OSError, ValueError) as exc:
        print(f"uvmgen: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
