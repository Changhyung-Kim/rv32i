"""Unit tests for uvmgen."""

from __future__ import annotations

import io
import json
import os
import contextlib
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from svcheck import check as sv_check  # noqa: E402

from uvmgen import cli  # noqa: E402
from uvmgen.config import ConfigError, Project, load_config  # noqa: E402
from uvmgen.generator import Generator  # noqa: E402
from uvmgen.minitemplate import TemplateError, render  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(REPO, "examples")

MINIMAL = {
    "project": "tiny",
    "agents": [
        {
            "name": "bus",
            "signals": [
                {"name": "req", "width": 1, "dir": "out"},
                {"name": "addr", "width": 32, "dir": "out"},
                {"name": "rdata", "width": 32, "dir": "in"},
            ],
        }
    ],
}


def squeeze(text):
    """Collapse runs of whitespace, so assertions ignore alignment padding."""
    return " ".join(text.split())


def minimal(**overrides):
    data = json.loads(json.dumps(MINIMAL))
    data.update(overrides)
    return data


class TestMiniTemplate(unittest.TestCase):
    def test_variable_and_dotted_lookup(self):
        self.assertEqual(render("{{a}}/{{b.c}}", {"a": 1, "b": {"c": "x"}}), "1/x")

    def test_missing_variable_renders_empty(self):
        self.assertEqual(render("[{{nope}}]", {}), "[]")

    def test_filters(self):
        self.assertEqual(render("{{n|upper}}", {"n": "abc"}), "ABC")
        with self.assertRaises(TemplateError):
            render("{{n|nosuch}}", {"n": "abc"})

    def test_list_section_repeats_and_exposes_loop_state(self):
        out = render("{{#xs}}{{@number}}:{{v}}{{#@notlast}},{{/@notlast}}{{/xs}}",
                     {"xs": [{"v": "a"}, {"v": "b"}]})
        self.assertEqual(out, "1:a,2:b")

    def test_scalar_list_section(self):
        self.assertEqual(render("{{#xs}}[{{.}}]{{/xs}}", {"xs": ["a", "b"]}), "[a][b]")

    def test_inverted_section(self):
        self.assertEqual(render("{{^xs}}none{{/xs}}", {"xs": []}), "none")
        self.assertEqual(render("{{^xs}}none{{/xs}}", {"xs": [1]}), "")

    def test_outer_scope_visible_inside_section(self):
        out = render("{{#xs}}{{top}}-{{v}} {{/xs}}", {"top": "T", "xs": [{"v": 1}]})
        self.assertEqual(out, "T-1 ")

    def test_standalone_block_tags_do_not_leak_blank_lines(self):
        out = render("a\n{{#xs}}\n  {{v}}\n{{/xs}}\nb\n", {"xs": [{"v": 1}, {"v": 2}]})
        self.assertEqual(out, "a\n  1\n  2\nb\n")

    def test_inline_section_keeps_its_line(self):
        # Regression: an inline {{#d}}...{{/d}} used to swallow the line break.
        out = render("x {{n}};{{#d}} // {{d}}{{/d}}\ny\n", {"n": "s", "d": "c"})
        self.assertEqual(out, "x s; // c\ny\n")
        out = render("x {{n}};{{#d}} // {{d}}{{/d}}\ny\n", {"n": "s"})
        self.assertEqual(out, "x s;\ny\n")

    def test_comment_tag_is_dropped(self):
        self.assertEqual(render("a{{! hidden }}b", {}), "ab")

    def test_unbalanced_sections_are_rejected(self):
        with self.assertRaises(TemplateError):
            render("{{#a}}x", {"a": 1})
        with self.assertRaises(TemplateError):
            render("{{#a}}x{{/b}}", {"a": 1})
        with self.assertRaises(TemplateError):
            render("x{{/a}}", {})


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        project = Project.from_dict(minimal())
        self.assertEqual(project.pfx, "tiny")
        self.assertEqual(project.tests, ["sanity", "random"])
        self.assertTrue(project.agents[0].active)
        self.assertEqual(project.agents[0].role, "master")

    def test_signal_shorthand_and_widths(self):
        project = Project.from_dict(minimal(agents=[{"name": "a", "signals": ["s"]}]))
        signal = project.agents[0].signals[0]
        self.assertEqual((signal.name, signal.width, signal.dir), ("s", 1, "out"))
        self.assertEqual(signal.packed, "")

    def test_parameterised_width(self):
        project = Project.from_dict(minimal(agents=[
            {"name": "a", "signals": [{"name": "d", "width": "DW"}]}]))
        self.assertEqual(project.agents[0].signals[0].packed, "[DW-1:0]")

    def test_master_and_slave_drive_opposite_signals(self):
        master = Project.from_dict(minimal()).agents[0]
        self.assertEqual([s.name for s in master.driven()], ["req", "addr"])
        self.assertEqual([s.name for s in master.sampled()], ["rdata"])

        data = minimal()
        data["agents"][0]["role"] = "slave"
        slave = Project.from_dict(data).agents[0]
        self.assertEqual([s.name for s in slave.driven()], ["rdata"])
        self.assertEqual([s.name for s in slave.sampled()], ["req", "addr"])

    def test_passive_role_forces_inactive(self):
        data = minimal()
        data["agents"][0]["role"] = "passive"
        agent = Project.from_dict(data).agents[0]
        self.assertFalse(agent.active)
        self.assertEqual(agent.role, "master")

    def test_direction_aliases(self):
        data = minimal()
        data["agents"][0]["signals"][0]["dir"] = "OUTPUT"
        data["agents"][0]["signals"][2]["dir"] = "input"
        agent = Project.from_dict(data).agents[0]
        self.assertEqual([s.dir for s in agent.signals], ["out", "out", "in"])

    def test_active_low_and_active_high_reset_expressions(self):
        low = Project.from_dict(minimal()).context()["agents"][0]
        self.assertEqual(low["reset_asserted_vif"], "vif.rst_n === 1'b0")
        high = Project.from_dict(minimal(reset="rst", reset_active_low=False))
        ctx = high.context()["agents"][0]
        self.assertEqual(ctx["reset_asserted_vif"], "vif.rst === 1'b1")
        self.assertEqual(ctx["reset_released"], "rst === 1'b0")

    def test_monitor_valid_expression_prefers_a_request_signal(self):
        agent = Project.from_dict(minimal()).context()["agents"][0]
        self.assertEqual(agent["valid_expr"], "vif.mon_cb.req === 1'b1")

    def test_monitor_valid_expression_falls_back(self):
        project = Project.from_dict(minimal(agents=[
            {"name": "a", "signals": [{"name": "d", "width": 8, "dir": "out"}]}]))
        self.assertEqual(project.context()["agents"][0]["valid_expr"], "1'b1")

    def test_rejects_bad_identifiers(self):
        for bad in ("1abc", "with space", "class", ""):
            with self.assertRaises(ConfigError):
                Project.from_dict(minimal(project=bad))

    def test_rejects_duplicate_agents_and_signals(self):
        data = minimal()
        data["agents"] = [data["agents"][0], data["agents"][0]]
        with self.assertRaises(ConfigError) as ctx:
            Project.from_dict(data)
        self.assertIn("duplicate agent", str(ctx.exception))

        data = minimal()
        data["agents"][0]["signals"].append({"name": "req"})
        with self.assertRaises(ConfigError) as ctx:
            Project.from_dict(data)
        self.assertIn("duplicate signal", str(ctx.exception))

    def test_rejects_unknown_keys_and_bad_values(self):
        with self.assertRaises(ConfigError):
            Project.from_dict(minimal(scorebord=True))
        with self.assertRaises(ConfigError):
            Project.from_dict(minimal(agents=[{"name": "a", "signals": [
                {"name": "s", "dir": "sideways"}]}]))
        with self.assertRaises(ConfigError):
            Project.from_dict(minimal(agents=[{"name": "a", "signals": [
                {"name": "s", "width": 0}]}]))
        with self.assertRaises(ConfigError):
            Project.from_dict(minimal(agents=[{"name": "a", "signals": []}]))
        with self.assertRaises(ConfigError):
            Project.from_dict(minimal(clock_period_ns=0))

    def test_loads_yaml_and_json_examples(self):
        yaml_project = load_config(os.path.join(EXAMPLES, "rv32i_core.yaml"))
        self.assertEqual(yaml_project.name, "rv32i")
        self.assertEqual(len(yaml_project.agents), 4)
        self.assertIsNotNone(yaml_project.dut)
        json_project = load_config(os.path.join(EXAMPLES, "simple_bus.json"))
        self.assertEqual(json_project.name, "simple")
        self.assertFalse(json_project.virtual_sequencer)

    def test_missing_file(self):
        with self.assertRaises(ConfigError):
            load_config("/definitely/not/here.yaml")


class TestGenerator(unittest.TestCase):
    def files(self, data):
        return {f.path: f.content for f in Generator(Project.from_dict(data)).render_all()}

    def test_expected_file_set(self):
        paths = set(self.files(minimal()))
        for expected in (
            "agents/bus/tiny_bus_if.sv",
            "agents/bus/tiny_bus_seq_item.svh",
            "agents/bus/tiny_bus_driver.svh",
            "agents/bus/tiny_bus_monitor.svh",
            "agents/bus/tiny_bus_sequencer.svh",
            "agents/bus/tiny_bus_coverage.svh",
            "agents/bus/tiny_bus_agent.svh",
            "agents/bus/tiny_bus_agent_cfg.svh",
            "agents/bus/tiny_bus_seq_lib.svh",
            "agents/bus/tiny_bus_pkg.sv",
            "env/tiny_env.svh",
            "env/tiny_env_cfg.svh",
            "env/tiny_scoreboard.svh",
            "env/tiny_virtual_sequencer.svh",
            "env/tiny_vseq_lib.svh",
            "env/tiny_env_pkg.sv",
            "tests/tiny_base_test.svh",
            "tests/tiny_sanity_test.svh",
            "tests/tiny_random_test.svh",
            "tests/tiny_test_pkg.sv",
            "tb/tiny_tb_top.sv",
            "filelist.f",
            "Makefile",
            "README.md",
        ):
            self.assertIn(expected, paths)

    def test_optional_blocks_are_dropped(self):
        paths = set(self.files(minimal(scoreboard=False, virtual_sequencer=False)))
        self.assertNotIn("env/tiny_scoreboard.svh", paths)
        self.assertNotIn("env/tiny_virtual_sequencer.svh", paths)
        self.assertNotIn("env/tiny_vseq_lib.svh", paths)
        self.assertIn("env/tiny_env.svh", paths)

    def test_one_directory_per_agent(self):
        data = minimal()
        data["agents"].append({"name": "irq", "signals": ["pin"]})
        paths = set(self.files(data))
        self.assertIn("agents/irq/tiny_irq_if.sv", paths)
        self.assertIn("agents/bus/tiny_bus_if.sv", paths)

    def test_test_files_follow_the_test_list(self):
        paths = set(self.files(minimal(tests=["smoke", "stress"])))
        self.assertIn("tests/tiny_smoke_test.svh", paths)
        self.assertIn("tests/tiny_stress_test.svh", paths)
        self.assertNotIn("tests/tiny_random_test.svh", paths)

    def test_slave_driver_drives_the_response_signals(self):
        data = minimal()
        data["agents"][0]["role"] = "slave"
        driver = squeeze(self.files(data)["agents/bus/tiny_bus_driver.svh"])
        self.assertIn("vif.slv_cb.rdata <= item.rdata;", driver)
        self.assertNotIn("vif.slv_cb.req <= item.req;", driver)

    def test_master_driver_drives_the_request_signals(self):
        driver = squeeze(self.files(minimal())["agents/bus/tiny_bus_driver.svh"])
        self.assertIn("vif.mst_cb.req <= item.req;", driver)
        self.assertIn("item.rdata = vif.mst_cb.rdata;", driver)

    def test_dut_instantiation_is_emitted(self):
        data = minimal(dut={
            "module": "tiny_top",
            "parameters": {"W": 8},
            "connections": {"clk_i": "clk", "req_o": "bus_if.req"},
        })
        top = self.files(data)["tb/tiny_tb_top.sv"]
        self.assertIn("tiny_top #(", top)
        self.assertIn(".W(8)", top)
        self.assertIn(".req_o(bus_if.req)", top)
        self.assertNotIn("TODO: instantiate the DUT", top)

    def test_stub_is_generated_with_resolved_port_directions(self):
        data = minimal(dut={"module": "tiny_top", "stub": True})
        files = self.files(data)
        stub = files["tb/tiny_top_stub.sv"]
        # The testbench drives req/addr (master agent), so they are DUT inputs;
        # rdata comes back from the design, so it is an output.
        self.assertIn("input  logic        req,", stub)
        self.assertIn("input  logic [31:0] addr,", stub)
        self.assertIn("output logic [31:0] rdata", stub)
        self.assertIn("module tiny_top", stub)
        self.assertIn("assign rdata = '0;", squeeze(stub))
        # ...and it is wired up by name in the top and listed for compilation.
        self.assertIn(".addr(bus_if.addr)", files["tb/tiny_tb_top.sv"])
        self.assertIn("tb/tiny_top_stub.sv", files["filelist.f"])

    def test_stub_directions_follow_the_agent_role(self):
        data = minimal(dut={"module": "tiny_top", "stub": True})
        data["agents"][0]["role"] = "slave"
        stub = self.files(data)["tb/tiny_top_stub.sv"]
        # A slave agent answers the design, so req/addr come out of the design.
        self.assertIn("output logic        req,", stub)
        self.assertIn("input  logic [31:0] rdata", stub)

    def test_passive_agent_signals_are_stub_outputs(self):
        data = minimal(dut={"module": "tiny_top", "stub": True})
        data["agents"].append({"name": "obs", "role": "passive",
                               "signals": [{"name": "trace", "width": 8}]})
        stub = self.files(data)["tb/tiny_top_stub.sv"]
        self.assertIn("output logic [7:0]  trace", stub)

    def test_no_stub_unless_asked_for(self):
        paths = set(self.files(minimal(dut={"module": "tiny_top"})))
        self.assertNotIn("tb/tiny_top_stub.sv", paths)
        self.assertNotIn("tb/tiny_top_stub.sv", set(self.files(minimal())))

    def test_stub_name_wiring_conflicts_are_reported(self):
        data = minimal(dut={"module": "tiny_top", "stub": True})
        data["agents"].append({"name": "other", "signals": [{"name": "addr"}]})
        with self.assertRaises(ConfigError) as ctx:
            Project.from_dict(data)
        self.assertIn("explicit dut.connections", str(ctx.exception))

    def test_explicit_connections_win_over_name_wiring(self):
        data = minimal(dut={"module": "tiny_top", "stub": True,
                            "connections": {"clk_i": "clk",
                                            "a_o": "bus_if.addr"}})
        stub = self.files(data)["tb/tiny_top_stub.sv"]
        self.assertIn("input  logic [31:0] a_o", stub)
        self.assertNotIn("req", stub)

    def test_unresolvable_connection_is_flagged_in_the_stub(self):
        data = minimal(dut={"module": "tiny_top", "stub": True,
                            "connections": {"spare_i": "some_wire"}})
        stub = self.files(data)["tb/tiny_top_stub.sv"]
        self.assertIn("TODO: uvmgen could not resolve some_wire", stub)

    def test_without_dut_a_wiring_hint_is_emitted(self):
        top = self.files(minimal())["tb/tiny_tb_top.sv"]
        self.assertIn("TODO: instantiate the DUT", top)
        self.assertIn("// .addr (bus_if.addr),", squeeze(top))

    def test_include_guards_are_unique(self):
        guards = []
        for path, content in self.files(minimal()).items():
            if not path.endswith((".sv", ".svh")):
                continue
            for line in content.splitlines():
                if line.startswith("`define "):
                    guards.append(line.split()[1])
        self.assertEqual(len(guards), len(set(guards)), "duplicate include guard")

    def test_write_skips_existing_files_unless_forced(self):
        project = Project.from_dict(minimal())
        generator = Generator(project)
        with tempfile.TemporaryDirectory() as tmp:
            first = generator.write(tmp)
            self.assertTrue(all(f.status == "new" for f in first))

            target = os.path.join(tmp, "agents/bus/tiny_bus_driver.svh")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write("// hand edited\n")

            second = {f.path: f.status for f in generator.write(tmp)}
            self.assertEqual(second["agents/bus/tiny_bus_driver.svh"], "skipped")
            self.assertEqual(second["env/tiny_env.svh"], "unchanged")
            with open(target, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "// hand edited\n")

            third = {f.path: f.status for f in generator.write(tmp, force=True, backup=True)}
            self.assertEqual(third["agents/bus/tiny_bus_driver.svh"], "overwritten")
            self.assertTrue(os.path.exists(target + ".bak"))
            with open(target, encoding="utf-8") as handle:
                self.assertIn("class tiny_bus_driver", handle.read())

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "tb")
            Generator(Project.from_dict(minimal())).write(out, dry_run=True)
            self.assertFalse(os.path.exists(out))


class TestGeneratedSystemVerilog(unittest.TestCase):
    """Structural checks over everything the examples generate."""

    def all_files(self):
        for name in ("rv32i_core.yaml", "simple_bus.json"):
            project = load_config(os.path.join(EXAMPLES, name))
            for item in Generator(project).render_all():
                yield name, item

    def test_generated_sources_are_structurally_sound(self):
        checked = 0
        for config, item in self.all_files():
            if not item.path.endswith((".sv", ".svh")):
                continue
            checked += 1
            problems = sv_check(item.content)
            self.assertEqual(problems, [], f"{config}:{item.path}: {problems}")
        self.assertGreater(checked, 20)

    def test_no_unrendered_markers_anywhere(self):
        for config, item in self.all_files():
            self.assertNotIn("{{", item.content, f"{config}:{item.path}")

    def test_every_class_is_registered_with_the_factory(self):
        for config, item in self.all_files():
            if not item.path.endswith(".svh"):
                continue
            classes = [line for line in item.content.splitlines()
                       if line.startswith("class ")]
            for decl in classes:
                name = decl.split()[1]
                self.assertTrue(
                    f"_utils({name})" in item.content
                    or f"_utils_begin({name})" in item.content,
                    f"{config}:{item.path}: {name} is not registered",
                )

    def test_packages_include_every_agent_file(self):
        project = load_config(os.path.join(EXAMPLES, "rv32i_core.yaml"))
        files = {f.path: f.content for f in Generator(project).render_all()}
        pkg = files["agents/imem/rv32i_imem_pkg.sv"]
        for suffix in ("seq_item", "agent_cfg", "sequencer", "driver", "monitor",
                       "coverage", "agent", "seq_lib"):
            self.assertIn(f'`include "rv32i_imem_{suffix}.svh"', pkg)
        # The interface must NOT be compiled inside the package.
        self.assertNotIn('`include "rv32i_imem_if.sv"', pkg)

    def test_example_stub_matches_the_dut_instantiation(self):
        project = load_config(os.path.join(EXAMPLES, "rv32i_core.yaml"))
        files = {f.path: f.content for f in Generator(project).render_all()}
        stub = files["tb/rv32i_core_stub.sv"]
        top = files["tb/rv32i_tb_top.sv"]
        for port in project.dut.connections:
            self.assertIn(port, stub, f"{port} missing from the stub")
            self.assertIn(f".{port}(", top)
        self.assertIn("output logic [31:0] instr_addr_o,", stub)
        self.assertIn("input  logic [31:0] instr_rdata_i,", stub)
        self.assertIn("output logic        rvfi_valid_o,", stub)

    def test_filelist_orders_interfaces_before_packages(self):
        project = load_config(os.path.join(EXAMPLES, "rv32i_core.yaml"))
        files = {f.path: f.content for f in Generator(project).render_all()}
        text = files["filelist.f"]
        self.assertLess(text.index("rv32i_imem_if.sv"), text.index("rv32i_imem_pkg.sv"))
        self.assertLess(text.index("rv32i_imem_pkg.sv"), text.index("rv32i_env_pkg.sv"))
        self.assertLess(text.index("rv32i_env_pkg.sv"), text.index("rv32i_test_pkg.sv"))
        self.assertLess(text.index("rv32i_test_pkg.sv"), text.index("rv32i_tb_top.sv"))

    def test_passive_agent_is_configured_passive(self):
        project = load_config(os.path.join(EXAMPLES, "rv32i_core.yaml"))
        files = {f.path: f.content for f in Generator(project).render_all()}
        # Alignment padding varies with the agent names, so compare on tokens.
        def squeeze(text):
            return " ".join(text.split())

        self.assertIn("cfg.retire_cfg.is_active = UVM_PASSIVE;",
                      squeeze(files["tests/rv32i_base_test.svh"]))
        self.assertIn("cfg.imem_cfg.is_active = UVM_ACTIVE;",
                      squeeze(files["tests/rv32i_base_test.svh"]))
        # A passive agent has no sequencer handle on the virtual sequencer.
        vseqr = files["env/rv32i_virtual_sequencer.svh"]
        self.assertIn("rv32i_imem_sequencer imem_sqr;", squeeze(vseqr))
        self.assertNotIn("retire_sqr", vseqr)


class TestCli(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_check_and_list(self):
        config = os.path.join(EXAMPLES, "rv32i_core.yaml")
        code, out, _ = self.run_cli("check", "-c", config)
        self.assertEqual(code, 0)
        self.assertIn("rv32i", out)

        code, out, _ = self.run_cli("list", "-c", config)
        self.assertEqual(code, 0)
        self.assertIn("tb/rv32i_tb_top.sv", out)

    def test_init_then_gen(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = os.path.join(tmp, "p.yaml")
            code, _, _ = self.run_cli("init", "-o", config, "-p", "widget")
            self.assertEqual(code, 0)

            # init must produce a config the generator accepts.
            code, _, _ = self.run_cli("check", "-c", config)
            self.assertEqual(code, 0)

            out_dir = os.path.join(tmp, "tb")
            code, out, _ = self.run_cli("gen", "-c", config, "-o", out_dir)
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(os.path.join(out_dir, "tb/widget_tb_top.sv")))
            self.assertIn("wrote", out)

            # a second init must refuse to clobber
            code, _, err = self.run_cli("init", "-o", config)
            self.assertEqual(code, 1)
            self.assertIn("already exists", err)

    def test_gen_reports_skipped_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = os.path.join(tmp, "p.json")
            with open(config, "w", encoding="utf-8") as handle:
                json.dump(MINIMAL, handle)
            out_dir = os.path.join(tmp, "tb")
            self.run_cli("gen", "-c", config, "-o", out_dir, "-q")
            with open(os.path.join(out_dir, "tb/tiny_tb_top.sv"), "w") as handle:
                handle.write("// mine\n")
            code, _, err = self.run_cli("gen", "-c", config, "-o", out_dir, "-q")
            self.assertEqual(code, 0)
            self.assertIn("tiny_tb_top.sv", err)

    def test_bad_config_exits_with_a_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = os.path.join(tmp, "bad.json")
            with open(config, "w", encoding="utf-8") as handle:
                json.dump({"project": "x"}, handle)
            code, _, err = self.run_cli("check", "-c", config)
            self.assertEqual(code, 2)
            self.assertIn("agents", err)

    def test_dump_templates(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "tpl")
            code, _, _ = self.run_cli("dump-templates", "-o", target)
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(os.path.join(target, "agent/driver.svh.tmpl")))

            # generating with the dumped copy must give identical output
            config = os.path.join(EXAMPLES, "simple_bus.json")
            project = load_config(config)
            builtin = {f.path: f.content for f in Generator(project).render_all()}
            custom = {f.path: f.content
                      for f in Generator(project, template_dir=target).render_all()}
            self.assertEqual(builtin, custom)


if __name__ == "__main__":
    unittest.main(verbosity=2)
