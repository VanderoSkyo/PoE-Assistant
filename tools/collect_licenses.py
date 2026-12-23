"""Copies every license text into the built application.  Usage: python tools/collect_licenses.py "dist/PoE Assistant"

Python packages are read from the environment that does the build, so the texts match the bundled versions."""
import pathlib
import re
import shutil
import sys
from importlib import metadata

ROOT = pathlib.Path(__file__).resolve().parent.parent
LICENSE_NAME = re.compile(r"(licen[cs]e|copying|notice|copyright)", re.I)


def requirement_name(line):
    return re.split(r"[\s<>=!~;\[(]", line.strip(), maxsplit=1)[0]


def runtime_packages():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    todo = [requirement_name(l) for l in lines if l.strip() and not l.startswith("#")]
    todo.append("pyinstaller")                       # its bootloader is part of the .exe
    seen = {}
    while todo:
        name = todo.pop()
        key = name.lower().replace("_", "-")
        if key in seen:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue                                 # optional dependency that is not installed
        seen[key] = dist
        if key != "pyinstaller":
            todo += [requirement_name(r) for r in dist.requires or [] if "extra ==" not in r]
    return seen


def main(target):
    out = pathlib.Path(target) / "licenses"
    shutil.copytree(ROOT / "licenses", out, dirs_exist_ok=True)
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(ROOT / name, pathlib.Path(target) / name)

    missing = []
    for key, dist in sorted(runtime_packages().items()):
        found = 0
        for f in dist.files or []:
            if not (LICENSE_NAME.search(f.name) and any(p.endswith(".dist-info") for p in f.parts)):
                continue
            source = pathlib.Path(dist.locate_file(f))
            if source.is_file():
                shutil.copy2(source, out / f"{key}-{dist.version}-{f.name}")
                found += 1
        if not found:
            missing.append(key)

    for candidate in (pathlib.Path(sys.base_prefix) / "LICENSE.txt",
                      pathlib.Path(sys.base_prefix) / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}" / "LICENSE.txt"):
        if candidate.is_file():                      # also covers OpenSSL and other libraries shipped with Python
            shutil.copy2(candidate, out / "Python.txt")
            break
    else:
        missing.append("python")

    print(f"{len(list(out.iterdir()))} license files written to {out}")
    if missing:
        sys.exit("No license text found for: " + ", ".join(missing))


if __name__ == "__main__":
    main(sys.argv[1])
