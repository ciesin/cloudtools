"""Shared helper for importing the numbered pipeline scripts under test."""

import importlib.util
import sys
from pathlib import Path

FOSS_DIR = Path(__file__).resolve().parent.parent


def import_script(filename: str):
    """Import a numbered pipeline script (e.g. '1_addPageName.py') as a module.

    Their filenames start with a digit, so they can't be imported normally.
    """
    mod_name = "foss_" + filename.replace(".py", "").replace("-", "_")
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, FOSS_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module
