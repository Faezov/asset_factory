"""Keep legacy script invocation and mutable module imports working after moves."""
from importlib import import_module
from runpy import run_module
import sys


def redirect(name, implementation):
    if name == "__main__":
        run_module(implementation, run_name="__main__", alter_sys=True)
    else:
        sys.modules[name] = import_module(implementation)
