"""uvmgen -- a UVM testbench template generator.

Describe the interfaces of a design in a few lines of YAML and get a complete,
compilable UVM environment: interfaces, sequence items, drivers, monitors,
sequencers, agents, coverage, a scoreboard, virtual sequences, tests, a
testbench top, a filelist and a Makefile.
"""

__version__ = "1.0.0"

from .config import ConfigError, Project, load_config  # noqa: F401
from .generator import Generator  # noqa: F401

__all__ = ["ConfigError", "Project", "load_config", "Generator", "__version__"]
