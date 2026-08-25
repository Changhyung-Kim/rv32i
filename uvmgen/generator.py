"""Turns a :class:`~uvmgen.config.Project` into a directory of UVM sources.

The mapping from template to output file lives in :data:`MANIFEST` so that the
set of generated files is data, not control flow: adding a new file to the
skeleton is one entry, and ``uvmgen list`` can print the plan without writing
anything.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .config import Project
from .minitemplate import render

__all__ = ["Generator", "GeneratedFile", "MANIFEST", "TEMPLATE_DIR"]

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")

# Scope decides how many times a template is rendered and what extra context it
# gets: once for the project, once per agent, or once per configured test.
SCOPE_PROJECT = "project"
SCOPE_AGENT = "agent"
SCOPE_TEST = "test"
SCOPE_STUB = "stub"   # the project context with the DUT stub ports merged in


@dataclass(frozen=True)
class Rule:
    """One template and where its output lands."""

    template: str
    output: str                       # rendered with the same context
    scope: str = SCOPE_PROJECT
    when: Optional[Callable[[Dict[str, Any]], bool]] = None

    def enabled(self, context: Dict[str, Any]) -> bool:
        return True if self.when is None else bool(self.when(context))


MANIFEST: Tuple[Rule, ...] = (
    # -- per agent -----------------------------------------------------
    Rule("agent/if.sv.tmpl", "agents/{{name}}/{{apfx}}_if.sv", SCOPE_AGENT),
    Rule("agent/seq_item.svh.tmpl", "agents/{{name}}/{{apfx}}_seq_item.svh", SCOPE_AGENT),
    Rule("agent/agent_cfg.svh.tmpl", "agents/{{name}}/{{apfx}}_agent_cfg.svh", SCOPE_AGENT),
    Rule("agent/sequencer.svh.tmpl", "agents/{{name}}/{{apfx}}_sequencer.svh", SCOPE_AGENT),
    Rule("agent/driver.svh.tmpl", "agents/{{name}}/{{apfx}}_driver.svh", SCOPE_AGENT),
    Rule("agent/monitor.svh.tmpl", "agents/{{name}}/{{apfx}}_monitor.svh", SCOPE_AGENT),
    Rule("agent/coverage.svh.tmpl", "agents/{{name}}/{{apfx}}_coverage.svh", SCOPE_AGENT),
    Rule("agent/agent.svh.tmpl", "agents/{{name}}/{{apfx}}_agent.svh", SCOPE_AGENT),
    Rule("agent/seq_lib.svh.tmpl", "agents/{{name}}/{{apfx}}_seq_lib.svh", SCOPE_AGENT),
    Rule("agent/pkg.sv.tmpl", "agents/{{name}}/{{apfx}}_pkg.sv", SCOPE_AGENT),
    # -- environment ---------------------------------------------------
    Rule("env/env_cfg.svh.tmpl", "env/{{pfx}}_env_cfg.svh"),
    Rule("env/scoreboard.svh.tmpl", "env/{{pfx}}_scoreboard.svh",
         when=lambda c: c["scoreboard"]),
    Rule("env/virtual_sequencer.svh.tmpl", "env/{{pfx}}_virtual_sequencer.svh",
         when=lambda c: c["virtual_sequencer"]),
    Rule("env/env.svh.tmpl", "env/{{pfx}}_env.svh"),
    Rule("env/vseq_lib.svh.tmpl", "env/{{pfx}}_vseq_lib.svh",
         when=lambda c: c["virtual_sequencer"]),
    Rule("env/pkg.sv.tmpl", "env/{{pfx}}_env_pkg.sv"),
    # -- tests ---------------------------------------------------------
    Rule("test/base_test.svh.tmpl", "tests/{{pfx}}_base_test.svh"),
    Rule("test/test.svh.tmpl", "tests/{{pfx}}_{{test.name}}_test.svh", SCOPE_TEST),
    Rule("test/pkg.sv.tmpl", "tests/{{pfx}}_test_pkg.sv"),
    # -- top level and build -------------------------------------------
    Rule("tb/tb_top.sv.tmpl", "tb/{{pfx}}_tb_top.sv"),
    Rule("tb/dut_stub.sv.tmpl", "tb/{{dut.module}}_stub.sv", SCOPE_STUB,
         when=lambda c: c["has_dut_stub"]),
    Rule("build/filelist.f.tmpl", "filelist.f"),
    Rule("build/Makefile.tmpl", "Makefile"),
    Rule("build/README.md.tmpl", "README.md"),
)


@dataclass
class GeneratedFile:
    """One rendered file and what happened to it."""

    path: str            # relative to the output directory
    content: str
    status: str = "new"  # new | overwritten | skipped | unchanged

    @property
    def written(self) -> bool:
        return self.status in ("new", "overwritten")


class Generator:
    """Renders the manifest for a project."""

    def __init__(self, project: Project, template_dir: str = TEMPLATE_DIR,
                 manifest: Iterable[Rule] = MANIFEST) -> None:
        self.project = project
        self.template_dir = template_dir
        self.manifest = tuple(manifest)
        self._cache: Dict[str, str] = {}

    # -- rendering -------------------------------------------------------
    def _template(self, name: str) -> str:
        if name not in self._cache:
            path = os.path.join(self.template_dir, name)
            if not os.path.isfile(path):
                raise FileNotFoundError(f"template not found: {path}")
            with open(path, "r", encoding="utf-8") as handle:
                self._cache[name] = handle.read()
        return self._cache[name]

    def _contexts(self, rule: Rule, base: Dict[str, Any]) -> List[Dict[str, Any]]:
        if rule.scope == SCOPE_AGENT:
            return [{**base, **agent, "agent": agent} for agent in base["agents"]]
        if rule.scope == SCOPE_TEST:
            return [{**base, "test": test} for test in base["tests"]]
        if rule.scope == SCOPE_STUB:
            return [{**base, **base["dut_stub"]}]
        return [base]

    def render_all(self) -> List[GeneratedFile]:
        """Render every enabled rule and return the files in manifest order."""
        base = self.project.context()
        files: List[GeneratedFile] = []
        seen: Dict[str, str] = {}
        for rule in self.manifest:
            if not rule.enabled(base):
                continue
            template = self._template(rule.template)
            for context in self._contexts(rule, base):
                path = render(rule.output, context)
                if path in seen:
                    raise ValueError(
                        f"two templates both write {path!r} "
                        f"({seen[path]} and {rule.template})"
                    )
                seen[path] = rule.template
                files.append(GeneratedFile(path, render(template, context)))
        return files

    # -- writing ---------------------------------------------------------
    def write(self, out_dir: str, force: bool = False, dry_run: bool = False,
              backup: bool = False) -> List[GeneratedFile]:
        """Write the rendered files under ``out_dir``.

        Existing files are left alone unless ``force`` is set, so re-running the
        generator after hand-editing the driver is safe.
        """
        files = self.render_all()
        for item in files:
            target = os.path.join(out_dir, item.path)
            if os.path.exists(target):
                with open(target, "r", encoding="utf-8") as handle:
                    current = handle.read()
                if current == item.content:
                    item.status = "unchanged"
                    continue
                if not force:
                    item.status = "skipped"
                    continue
                item.status = "overwritten"
            if dry_run:
                continue
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            if backup and item.status == "overwritten":
                shutil.copyfile(target, target + ".bak")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(item.content)
        return files
