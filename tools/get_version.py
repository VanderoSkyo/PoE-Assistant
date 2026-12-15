"""Prints APP_VERSION from poe_assistant.py (used by the build scripts and CI)."""
import pathlib
import re

source = pathlib.Path(__file__).resolve().parent.parent.joinpath("poe_assistant.py").read_text(encoding="utf-8")
print(re.search(r'APP_VERSION\s*=\s*"([^"]+)"', source).group(1))
