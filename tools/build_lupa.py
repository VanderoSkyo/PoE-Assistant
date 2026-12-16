"""
Builds a 'lupa' wheel that bundles the CURRENT LuaJIT (v2.1 branch).

Why: the 'lupa' package on PyPI ships a LuaJIT snapshot from the day it was released. Newer Path of Building
releases use LuaJIT syntax extensions (+=, ?., ??, continue ...) that only recent LuaJIT builds understand.
This script takes lupa's source distribution, swaps in a fresh LuaJIT and builds a wheel from it.

Usage:  python tools/build_lupa.py [--out wheelhouse] [--lupa-version 2.8] [--branch v2.1]
Needs:  git, a C compiler (MSVC on Windows), setuptools + wheel, and internet access.
"""
import argparse
import glob
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile


def run(cmd, **kw):
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, **kw)


def _force_remove(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)      # git objects are read-only on Windows
    func(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="wheelhouse")
    ap.add_argument("--lupa-version", default="2.8")
    ap.add_argument("--branch", default="v2.1")
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    work = tempfile.mkdtemp(prefix="lupa_build_")
    try:
        run([sys.executable, "-m", "pip", "download", f"lupa=={args.lupa_version}", "--no-binary", ":all:",
             "--no-deps", "-d", work])
        sdist = glob.glob(os.path.join(work, "lupa-*.tar.gz"))[0]
        with tarfile.open(sdist) as tar:
            tar.extractall(work)
        src = [d for d in glob.glob(os.path.join(work, "lupa-*")) if os.path.isdir(d)][0]

        # keep only the LuaJIT 2.1 bundle (the app does not need the other Lua versions) ...
        third = os.path.join(src, "third-party")
        for name in os.listdir(third):
            if name != "luajit21":
                shutil.rmtree(os.path.join(third, name), ignore_errors=True)

        # ... and replace its sources with a fresh checkout of the LuaJIT branch
        fresh = os.path.join(work, "luajit-src")
        run(["git", "clone", "--depth", "1", "--branch", args.branch, "https://github.com/LuaJIT/LuaJIT.git", fresh])
        stamp = subprocess.check_output(["git", "-C", fresh, "log", "-1", "--format=%ct"], text=True).strip()
        shutil.rmtree(os.path.join(fresh, ".git"), onerror=_force_remove)
        shutil.rmtree(os.path.join(third, "luajit21"), onerror=_force_remove)
        shutil.copytree(fresh, os.path.join(third, "luajit21"))
        with open(os.path.join(third, "luajit21", ".relver"), "w") as f:   # becomes the 2.1.<stamp> version string
            f.write(stamp + "\n")

        run([sys.executable, "setup.py", "bdist_wheel", "--use-bundle"], cwd=src)
        wheels = glob.glob(os.path.join(src, "dist", "*.whl"))
        if not wheels:
            sys.exit("no wheel was produced")
        os.makedirs(out, exist_ok=True)
        for w in wheels:
            shutil.copy2(w, out)
            print("built:", os.path.join(out, os.path.basename(w)))
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
