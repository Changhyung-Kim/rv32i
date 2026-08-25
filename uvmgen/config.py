"""Configuration model for the UVM template generator.

A project description is a small YAML (or JSON) document::

    project: rv32i
    clock: clk
    reset: rst_n
    agents:
      - name: imem
        role: slave
        signals:
          - {name: req,   width: 1,  dir: out}
          - {name: addr,  width: 32, dir: out}
          - {name: rdata, width: 32, dir: in}

Signal directions are always written from the point of view of the *master*
(the initiator) of the protocol, which is what a datasheet timing diagram shows.
The generator derives the slave and monitor views from it, so a responder agent
is described with exactly the same signal table as a driving one.
"""

from __future__ import annotations

import json
import keyword
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

__all__ = [
    "ConfigError",
    "Signal",
    "Agent",
    "Dut",
    "Project",
    "load_config",
]

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# A few SystemVerilog keywords that would silently break generated code if they
# were used as a signal or agent name.  Not exhaustive, just the plausible ones.
_SV_KEYWORDS = {
    "always", "assign", "begin", "bit", "byte", "case", "class", "clocking",
    "config", "default", "do", "else", "end", "endclass", "endfunction",
    "endinterface", "endmodule", "endtask", "enum", "event", "extends", "final",
    "for", "force", "forever", "function", "genvar", "if", "import", "initial",
    "inout", "input", "int", "interface", "join", "local", "logic", "longint",
    "modport", "module", "new", "output", "package", "parameter", "program",
    "property", "rand", "randc", "reg", "return", "sequence", "shortint",
    "signed", "static", "string", "struct", "super", "task", "this", "time",
    "type", "typedef", "union", "unsigned", "var", "virtual", "void", "wait",
    "while", "wire", "with",
}

_DIR_ALIASES = {
    "out": "out", "output": "out", "o": "out", "master": "out", "m2s": "out",
    "mst2slv": "out", "drive": "out", "req": "out",
    "in": "in", "input": "in", "i": "in", "slave": "in", "s2m": "in",
    "slv2mst": "in", "rsp": "in",
    "inout": "inout", "bidir": "inout", "io": "inout",
}


class ConfigError(ValueError):
    """Raised when a project description is malformed."""


def _check_ident(value: Any, what: str) -> str:
    if not isinstance(value, str) or not _IDENT.match(value):
        raise ConfigError(f"{what}: {value!r} is not a valid SystemVerilog identifier")
    if value in _SV_KEYWORDS or keyword.iskeyword(value):
        raise ConfigError(f"{what}: {value!r} is a reserved keyword")
    return value


def _pop_unknown(data: Dict[str, Any], known: set, what: str) -> None:
    unknown = sorted(set(data) - known)
    if unknown:
        raise ConfigError(f"{what}: unknown key(s) {', '.join(unknown)}")


@dataclass
class Signal:
    """One wire of a protocol interface."""

    name: str
    width: Any = 1          # int, or a string parameter/macro expression
    dir: str = "out"        # master's point of view: out|in|inout
    rand: Optional[bool] = None
    desc: str = ""
    reset_value: Optional[str] = None

    _KNOWN = {"name", "width", "dir", "rand", "desc", "reset_value"}

    @classmethod
    def from_dict(cls, data: Any, where: str) -> "Signal":
        if isinstance(data, str):          # shorthand: "- addr" == 1 bit output
            data = {"name": data}
        if not isinstance(data, dict):
            raise ConfigError(f"{where}: a signal must be a mapping or a name")
        _pop_unknown(data, cls._KNOWN, where)
        name = _check_ident(data.get("name"), f"{where}.name")
        width = data.get("width", 1)
        if isinstance(width, bool) or not isinstance(width, (int, str)):
            raise ConfigError(f"{where}.width: expected an int or an expression")
        if isinstance(width, int) and width < 1:
            raise ConfigError(f"{where}.width: must be >= 1, got {width}")
        raw_dir = str(data.get("dir", "out")).lower()
        if raw_dir not in _DIR_ALIASES:
            raise ConfigError(
                f"{where}.dir: {raw_dir!r} is not one of out/in/inout"
            )
        rand = data.get("rand")
        if rand is not None and not isinstance(rand, bool):
            raise ConfigError(f"{where}.rand: expected true/false")
        return cls(
            name=name,
            width=width,
            dir=_DIR_ALIASES[raw_dir],
            rand=rand,
            desc=str(data.get("desc", "")),
            reset_value=data.get("reset_value"),
        )

    # -- derived ---------------------------------------------------------
    @property
    def is_vector(self) -> bool:
        return not (isinstance(self.width, int) and self.width == 1)

    @property
    def packed(self) -> str:
        """The packed dimension, e.g. ``[31:0]`` (empty for scalars)."""
        if not self.is_vector:
            return ""
        if isinstance(self.width, int):
            return f"[{self.width - 1}:0]"
        return f"[{self.width}-1:0]"

    @property
    def default_reset_value(self) -> str:
        if self.reset_value is not None:
            return str(self.reset_value)
        return "'0"

    def context(self, pad: int = 0, name_pad: int = 0) -> Dict[str, Any]:
        decl = f"logic {self.packed}".rstrip()
        is_rand = self.rand if self.rand is not None else (self.dir == "out")
        return {
            "name": self.name,
            "name_pad": self.name.ljust(name_pad),
            "name_comma": f"{self.name},".ljust(name_pad + 2),
            # Padding that aligns text placed *after* "cp_<name>:".
            "label_pad": " " * (name_pad - len(self.name)),
            "width": self.width,
            "packed": self.packed,
            "decl": decl,
            "decl_pad": decl.ljust(pad),
            "is_vector": self.is_vector,
            "dir": self.dir,
            "is_out": self.dir == "out",
            "is_in": self.dir == "in",
            "is_inout": self.dir == "inout",
            "rand": is_rand,
            "rand_kw": "rand " if is_rand else "     ",
            "desc": self.desc,
            "reset_value": self.default_reset_value,
        }


@dataclass
class Agent:
    """One UVM agent and the interface it drives or observes."""

    name: str
    role: str = "master"
    active: bool = True
    coverage: bool = True
    signals: List[Signal] = field(default_factory=list)
    clock: Optional[str] = None
    reset: Optional[str] = None
    reset_active_low: Optional[bool] = None
    desc: str = ""

    _KNOWN = {
        "name", "role", "active", "coverage", "signals", "clock", "reset",
        "reset_active_low", "desc",
    }

    @classmethod
    def from_dict(cls, data: Any, where: str) -> "Agent":
        if not isinstance(data, dict):
            raise ConfigError(f"{where}: an agent must be a mapping")
        _pop_unknown(data, cls._KNOWN, where)
        name = _check_ident(data.get("name"), f"{where}.name")
        role = str(data.get("role", "master")).lower()
        if role not in ("master", "slave", "passive", "monitor"):
            raise ConfigError(
                f"{where}.role: {role!r} is not one of master/slave/passive"
            )
        active = bool(data.get("active", role not in ("passive", "monitor")))
        if role in ("passive", "monitor"):
            active = False
        raw_signals = data.get("signals") or []
        if not isinstance(raw_signals, list) or not raw_signals:
            raise ConfigError(f"{where}.signals: at least one signal is required")
        signals = [
            Signal.from_dict(sig, f"{where}.signals[{i}]")
            for i, sig in enumerate(raw_signals)
        ]
        seen: Dict[str, int] = {}
        for index, sig in enumerate(signals):
            if sig.name in seen:
                raise ConfigError(
                    f"{where}.signals: duplicate signal {sig.name!r} "
                    f"(indices {seen[sig.name]} and {index})"
                )
            seen[sig.name] = index
        reset_active_low = data.get("reset_active_low")
        return cls(
            name=name,
            role="master" if role in ("passive", "monitor") else role,
            active=active,
            coverage=bool(data.get("coverage", True)),
            signals=signals,
            clock=data.get("clock"),
            reset=data.get("reset"),
            reset_active_low=(
                None if reset_active_low is None else bool(reset_active_low)
            ),
            desc=str(data.get("desc", "")),
        )

    # -- derived ---------------------------------------------------------
    def driven(self) -> List[Signal]:
        """Signals this agent's driver owns, given its role."""
        driving = "out" if self.role == "master" else "in"
        return [s for s in self.signals if s.dir in (driving, "inout")]

    def sampled(self) -> List[Signal]:
        """Signals the driver waits on rather than drives."""
        driven = {s.name for s in self.driven()}
        return [s for s in self.signals if s.name not in driven]

    def _valid_expr(self) -> str:
        """A best-effort guess at "a transaction happened on the bus this cycle".

        The first one-bit request/valid style signal is used when there is one;
        otherwise the monitor samples every clock and the user narrows it down.
        """
        preferred = ("valid", "vld", "req", "en", "enable", "start", "stb", "cyc")
        candidates = [s for s in self.signals if s.dir == "out" and not s.is_vector]
        for hint in preferred:
            for sig in candidates:
                if hint in sig.name.lower():
                    return f"vif.mon_cb.{sig.name} === 1'b1"
        if candidates:
            return f"vif.mon_cb.{candidates[0].name} === 1'b1"
        return "1'b1"

    def context(self, project: "Project") -> Dict[str, Any]:
        clock = self.clock or project.clock
        reset = self.reset or project.reset
        active_low = (
            project.reset_active_low
            if self.reset_active_low is None
            else self.reset_active_low
        )
        pad = max((len(f"logic {s.packed}".rstrip()) for s in self.signals), default=0)
        name_pad = max((len(s.name) for s in self.signals), default=0)

        def ctx(signals: List[Signal]) -> List[Dict[str, Any]]:
            return [s.context(pad, name_pad) for s in signals]

        driven, sampled = self.driven(), self.sampled()
        rand_fields = [s for s in self.signals if (s.rand if s.rand is not None else s.dir == "out")]
        apfx = f"{project.pfx}_{self.name}"
        return {
            "name": self.name,
            "NAME": self.name.upper(),
            "apfx": apfx,
            "APFX": apfx.upper(),
            "valid_expr": self._valid_expr(),
            "desc": self.desc,
            "role": self.role,
            "is_master": self.role == "master",
            "is_slave": self.role == "slave",
            "active": self.active,
            "is_active": self.active,
            "coverage": self.coverage,
            "clock": clock,
            "reset": reset,
            "reset_active_low": active_low,
            "reset_active": f"!{reset}" if active_low else reset,
            "reset_inactive": reset if active_low else f"!{reset}",
            "reset_active_vif": f"!vif.{reset}" if active_low else f"vif.{reset}",
            "reset_inactive_vif": f"vif.{reset}" if active_low else f"!vif.{reset}",
            # Comparison forms, which read better than "!vif.rst_n === 1'b1".
            "reset_asserted": f"{reset} === 1'b{int(not active_low)}",
            "reset_released": f"{reset} === 1'b{int(active_low)}",
            "reset_asserted_vif": f"vif.{reset} === 1'b{int(not active_low)}",
            "reset_released_vif": f"vif.{reset} === 1'b{int(active_low)}",
            "cb": "mst_cb" if self.role == "master" else "slv_cb",
            "modport": "mst_mp" if self.role == "master" else "slv_mp",
            "signals": ctx(self.signals),
            # Fully qualified pin names for the testbench top, e.g. imem_if.addr
            "iface_signals": [
                {
                    "name": s.name,
                    "name_pad": s.name.ljust(name_pad),
                    "path": f"{self.name}_if.{s.name}",
                }
                for s in self.signals
            ],
            "driven_signals": ctx(driven),
            "sampled_signals": ctx(sampled),
            "rand_signals": ctx(rand_fields),
            "out_signals": ctx([s for s in self.signals if s.dir == "out"]),
            "in_signals": ctx([s for s in self.signals if s.dir == "in"]),
            "inout_signals": ctx([s for s in self.signals if s.dir == "inout"]),
            "has_out_signals": any(s.dir == "out" for s in self.signals),
            "has_in_signals": any(s.dir == "in" for s in self.signals),
            "has_inout_signals": any(s.dir == "inout" for s in self.signals),
        }


@dataclass
class Dut:
    """Optional DUT instantiation emitted into the testbench top."""

    module: str
    instance: str = "dut"
    parameters: Dict[str, Any] = field(default_factory=dict)
    connections: Dict[str, str] = field(default_factory=dict)
    stub: bool = False

    _KNOWN = {"module", "instance", "parameters", "connections", "connect", "stub"}

    @classmethod
    def from_dict(cls, data: Any, where: str) -> "Dut":
        if not isinstance(data, dict):
            raise ConfigError(f"{where}: dut must be a mapping")
        _pop_unknown(data, cls._KNOWN, where)
        module = _check_ident(data.get("module"), f"{where}.module")
        instance = data.get("instance", "dut")
        _check_ident(instance, f"{where}.instance")
        connections = data.get("connections", data.get("connect", {})) or {}
        if not isinstance(connections, dict):
            raise ConfigError(f"{where}.connections: expected a mapping port: signal")
        parameters = data.get("parameters", {}) or {}
        if not isinstance(parameters, dict):
            raise ConfigError(f"{where}.parameters: expected a mapping name: value")
        return cls(
            module,
            instance,
            parameters,
            {str(k): str(v) for k, v in connections.items()},
            bool(data.get("stub", False)),
        )

    def context(self) -> Dict[str, Any]:
        return {
            "module": self.module,
            "instance": self.instance,
            "stub": self.stub,
            "has_parameters": bool(self.parameters),
            "parameters": [
                {"name": k, "value": v} for k, v in self.parameters.items()
            ],
            "has_connections": bool(self.connections),
            "connections": [
                {"port": k, "signal": v} for k, v in self.connections.items()
            ],
        }


@dataclass
class Project:
    """A complete testbench description."""

    name: str
    agents: List[Agent]
    prefix: Optional[str] = None
    clock: str = "clk"
    reset: str = "rst_n"
    reset_active_low: bool = True
    clock_period_ns: float = 10.0
    reset_cycles: int = 5
    timescale: str = "1ns/1ps"
    timeout_ns: int = 1_000_000
    scoreboard: bool = True
    coverage: bool = True
    virtual_sequencer: bool = True
    tests: List[str] = field(default_factory=lambda: ["sanity", "random"])
    dut: Optional[Dut] = None
    author: str = ""

    _KNOWN = {
        "project", "name", "prefix", "clock", "reset", "reset_active_low",
        "clock_period_ns", "reset_cycles", "timescale", "timeout_ns",
        "scoreboard", "coverage", "virtual_sequencer", "tests", "agents",
        "dut", "author",
    }

    @classmethod
    def from_dict(cls, data: Any) -> "Project":
        if not isinstance(data, dict):
            raise ConfigError("config: the top level must be a mapping")
        _pop_unknown(data, cls._KNOWN, "config")
        name = data.get("project", data.get("name"))
        _check_ident(name, "config.project")
        raw_agents = data.get("agents") or []
        if not isinstance(raw_agents, list) or not raw_agents:
            raise ConfigError("config.agents: at least one agent is required")
        agents = [
            Agent.from_dict(a, f"config.agents[{i}]") for i, a in enumerate(raw_agents)
        ]
        seen: Dict[str, int] = {}
        for index, agent in enumerate(agents):
            if agent.name in seen:
                raise ConfigError(
                    f"config.agents: duplicate agent {agent.name!r} "
                    f"(indices {seen[agent.name]} and {index})"
                )
            seen[agent.name] = index
        prefix = data.get("prefix")
        if prefix is not None:
            _check_ident(prefix, "config.prefix")
        tests = data.get("tests", ["sanity", "random"]) or []
        if not isinstance(tests, list):
            raise ConfigError("config.tests: expected a list of test names")
        for test in tests:
            _check_ident(test, "config.tests[]")
        clock_period = data.get("clock_period_ns", 10.0)
        if not isinstance(clock_period, (int, float)) or clock_period <= 0:
            raise ConfigError("config.clock_period_ns: must be a positive number")
        dut = data.get("dut")
        project = cls(
            name=name,
            agents=agents,
            prefix=prefix,
            clock=_check_ident(data.get("clock", "clk"), "config.clock"),
            reset=_check_ident(data.get("reset", "rst_n"), "config.reset"),
            reset_active_low=bool(data.get("reset_active_low", True)),
            clock_period_ns=float(clock_period),
            reset_cycles=int(data.get("reset_cycles", 5)),
            timescale=str(data.get("timescale", "1ns/1ps")),
            timeout_ns=int(data.get("timeout_ns", 1_000_000)),
            scoreboard=bool(data.get("scoreboard", True)),
            coverage=bool(data.get("coverage", True)),
            virtual_sequencer=bool(data.get("virtual_sequencer", True)),
            tests=[str(t) for t in tests],
            dut=Dut.from_dict(dut, "config.dut") if dut else None,
            author=str(data.get("author", "")),
        )
        # A stub with no explicit port map is wired up by signal name.
        if project.dut and project.dut.stub and not project.dut.connections:
            project.dut.connections = project.auto_connections()
        return project

    # -- derived ---------------------------------------------------------
    @property
    def pfx(self) -> str:
        return self.prefix or self.name

    def auto_connections(self) -> Dict[str, str]:
        """Wire the DUT by signal name: port ``addr`` <- ``bus_if.addr``.

        Only used for a generated stub, where the port names are ours to
        choose.  Real RTL gets an explicit ``connections:`` map.
        """
        connections = {self.clock: self.clock, self.reset: self.reset}
        seen: Dict[str, str] = {}
        for agent in self.agents:
            for signal in agent.signals:
                if signal.name in (self.clock, self.reset):
                    raise ConfigError(
                        f"config.agents[{agent.name}].signals: {signal.name!r} "
                        f"collides with the clock/reset name; write an explicit "
                        f"dut.connections map"
                    )
                if signal.name in seen:
                    raise ConfigError(
                        f"config.dut: cannot wire the stub by name -- "
                        f"{signal.name!r} appears in both the {seen[signal.name]!r} "
                        f"and {agent.name!r} agents; write an explicit "
                        f"dut.connections map"
                    )
                seen[signal.name] = agent.name
                connections[signal.name] = f"{agent.name}_if.{signal.name}"
        return connections

    def stub_context(self) -> Optional[Dict[str, Any]]:
        """Port list for a generated DUT stub, or None when none is wanted.

        A port is an input exactly when the testbench actively drives the
        signal behind it, which makes the rule work for master agents (the
        testbench drives the requests), slave agents (it drives the responses)
        and passive agents (it drives nothing, so the DUT sources everything).
        """
        if self.dut is None or not self.dut.stub:
            return None

        index: Dict[str, Signal] = {}
        driven: set = set()
        for agent in self.agents:
            for signal in agent.signals:
                index[f"{agent.name}_if.{signal.name}"] = signal
            if agent.active:
                for signal in agent.driven():
                    driven.add(f"{agent.name}_if.{signal.name}")

        ports: List[Dict[str, Any]] = []
        for port, expr in self.dut.connections.items():
            signal = index.get(expr)
            if signal is not None:
                direction = "input" if expr in driven else "output"
                packed, note = signal.packed, signal.desc
            elif expr in (self.clock, self.reset):
                direction, packed, note = "input", "", ""
            else:
                # An expression uvmgen cannot resolve: keep the port so the
                # instantiation still elaborates, and say so loudly.
                direction, packed = "input", ""
                note = f"TODO: uvmgen could not resolve {expr}"
            ports.append({
                "name": port,
                "dir": direction,
                "packed": packed,
                "note": note,
                "is_output": direction == "output",
            })

        # "input " / "output" padded to the same width keeps the type column
        # straight, which a plain ljust of the whole declaration would not.
        def declaration(port: Dict[str, Any]) -> str:
            return f"{port['dir']:<6} logic {port['packed']}".rstrip()

        decl_pad = max(len(declaration(p)) for p in ports)
        name_pad = max(len(p["name"]) for p in ports)
        for port in ports:
            port["decl_pad"] = declaration(port).ljust(decl_pad)
            port["name_pad"] = port["name"].ljust(name_pad)
            port["note_pad"] = " " * (name_pad - len(port["name"]))
        outputs = [p for p in ports if p["is_output"]]
        inputs = [p for p in ports if not p["is_output"]]
        return {
            "module": self.dut.module,
            "MODULE": self.dut.module.upper(),
            "has_parameters": bool(self.dut.parameters),
            "parameters": [{"name": k, "value": v}
                           for k, v in self.dut.parameters.items()],
            "ports": ports,
            "outputs": outputs,
            "has_outputs": bool(outputs),
            "inputs": inputs,
            "has_inputs": bool(inputs),
            "unused_inputs": _wrap_names([p["name"] for p in inputs], indent=22),
        }

    def context(self) -> Dict[str, Any]:
        half_period = self.clock_period_ns / 2.0
        agents = [a.context(self) for a in self.agents]
        # Padding that lines up per-agent declarations in the env and the test,
        # where several agents with different name lengths sit side by side.
        type_pad = max((len(a["apfx"]) for a in agents), default=0) + len("_agent_cfg")
        field_pad = max((len(a["name"]) for a in agents), default=0) + len("_cfg")
        for agent in agents:
            agent["cfg_type_pad"] = f"{agent['apfx']}_agent_cfg".ljust(type_pad)
            agent["cfg_field_pad"] = f"{agent['name']}_cfg".ljust(field_pad)
            agent["agent_name_pad"] = agent["name"].ljust(field_pad - len("_cfg"))
            agent["agent_type_pad"] = f"{agent['apfx']}_agent".ljust(
                type_pad - len("_cfg"))
            agent["agent_inst_pad"] = f"{agent['name']}_agent".ljust(
                field_pad - len("_cfg") + len("_agent"))
            # Fully padded left hand sides, so the "=" of consecutive
            # assignments line up whatever the agent names are.
            agent["sqr_type_pad"] = f"{agent['apfx']}_sequencer".ljust(
                type_pad - len("_agent_cfg") + len("_sequencer"))
            agent["item_type_pad"] = f"{agent['apfx']}_seq_item".ljust(
                type_pad - len("_agent_cfg") + len("_seq_item"))
            agent["vseqr_lhs_pad"] = f"vseqr.{agent['name']}_sqr".ljust(
                len("vseqr.") + field_pad - len("_cfg") + len("_sqr"))
            lhs = f"cfg.{agent['name']}_cfg."
            width = len(f"cfg.{'x' * (field_pad - len('_cfg'))}_cfg.coverage_enable")
            agent["lhs_is_active"] = f"{lhs}is_active".ljust(width)
            agent["lhs_coverage_enable"] = f"{lhs}coverage_enable".ljust(width)
        return {
            "project": self.name,
            "PROJECT": self.name.upper(),
            "pfx": self.pfx,
            "PFX": self.pfx.upper(),
            "author": self.author,
            "clock": self.clock,
            "reset": self.reset,
            "reset_active_low": self.reset_active_low,
            "reset_active": f"!{self.reset}" if self.reset_active_low else self.reset,
            "reset_assert": "1'b0" if self.reset_active_low else "1'b1",
            "reset_deassert": "1'b1" if self.reset_active_low else "1'b0",
            "clock_period_ns": _num(self.clock_period_ns),
            "half_period_ns": _num(half_period),
            # Idle time a test waits after its sequences finish so the last
            # transaction can drain out of the DUT.
            "drain_ns": _num(self.clock_period_ns * 10),
            "reset_cycles": self.reset_cycles,
            "timescale": self.timescale,
            "timeout_ns": self.timeout_ns,
            "scoreboard": self.scoreboard,
            "coverage": self.coverage,
            "virtual_sequencer": self.virtual_sequencer,
            "agents": agents,
            "active_agents": [a for a in agents if a["active"]],
            "has_active_agents": any(a["active"] for a in agents),
            "tests": [
                {
                    "name": t,
                    "NAME": t.upper(),
                    # A "sanity"/"smoke" test walks one transaction per agent;
                    # anything else starts a randomised stream on all of them.
                    "is_sanity": t.lower() in ("sanity", "smoke", "basic", "hello"),
                }
                for t in self.tests
            ],
            "default_test": self.tests[0] if self.tests else "base",
            "has_dut": self.dut is not None,
            "dut": self.dut.context() if self.dut else {},
            "dut_stub": self.stub_context() or {},
            "has_dut_stub": self.stub_context() is not None,
        }


def _wrap_names(names: List[str], indent: int, width: int = 76) -> str:
    """Lay a comma separated name list out over several indented lines."""
    lines: List[str] = []
    current = ""
    for name in names:
        piece = f"{name}, "
        if current and indent + len(current) + len(piece) > width:
            lines.append(current.rstrip())
            current = ""
        current += piece
    if current:
        lines.append(current.rstrip().rstrip(","))
    pad = " " * indent
    return f"\n{pad}".join(lines)


def _num(value: float) -> str:
    """Format a float without a trailing ``.0`` so time literals read well."""
    return str(int(value)) if float(value).is_integer() else str(value)


def load_config(path: str) -> Project:
    """Load a project description from a YAML or JSON file."""
    if not os.path.isfile(path):
        raise ConfigError(f"config file not found: {path}")
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    suffix = os.path.splitext(path)[1].lower()
    if suffix == ".json":
        data = json.loads(text)
    else:
        try:
            import yaml  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise ConfigError(
                "PyYAML is required for YAML configs; install it with "
                "'pip install pyyaml' or use a .json config instead"
            ) from exc
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ConfigError(f"{path}: invalid YAML: {exc}") from exc
    return Project.from_dict(data)
