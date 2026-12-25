"""Run the real pipdeptree on small environments and compare its outputs. Usage: probe.py PIPDEPTREE WORKDIR."""
import json
import re
import subprocess
import sys
from pathlib import Path

EXE, WORK = str(Path(sys.argv[1]).absolute()), Path(sys.argv[2]).absolute()
WORK.mkdir(parents=True, exist_ok=True)


def sh(*args, cwd=None):
    result = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


def must(*args, cwd=None):
    code, out, err = sh(*args, cwd=cwd)
    if code:
        raise SystemExit(f"setup failed: {args}\n{out}\n{err}")
    return out


def line(case, value):
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    print(f"{case}\t{text.replace(str(WORK), 'WORK')}", flush=True)


def tool(*args):
    return sh(EXE, *args)


def site(name, packages, base=None):
    root = base or WORK / name
    for directory, lines in packages.items():
        folder = root / directory
        folder.mkdir(parents=True, exist_ok=True)
        if lines is not None:
            (folder / "METADATA").write_text("Metadata-Version: 2.1\n" + "\n".join(lines) + "\n")
    return root



def names(*args):
    code, out, err = tool(*args, "-o", "json")
    return [code, sorted(e["package"]["key"] for e in json.loads(out))] if out else [code, out, err]


APP = ["Name: app", "Version: 1", "Requires-Dist: dask[complete]"]
SELF = ["Name: dask", "Version: 1", "Requires-Dist: array; extra == 'array'", "Requires-Dist: dask[array]; extra == 'complete'"]
base = {"app-1.dist-info": APP, "dask-1.dist-info": SELF, "array-1.dist-info": ["Name: array", "Version: 1"]}
chain = dict(base, **{"dask-1.dist-info": ["Name: dask", "Version: 1", "Requires-Dist: array"], "app-1.dist-info": ["Name: app", "Version: 1", "Requires-Dist: dask"]})
ring = dict(base, **{"array-1.dist-info": ["Name: array", "Version: 1", "Requires-Dist: dask"]})
for name, packages in (("self extra", base), ("plain chain", chain), ("self extra in a larger cycle", ring)):
    where = ["--path", site(name.replace(" ", "-"), packages)]
    for extra in ([], ["--reverse"]):
        for package in ("app", "dask", "array"):
            line(f"{name}: {' '.join(extra)} --exclude {package} --exclude-dependencies", names(*where, *extra, "-e", package, "--exclude-dependencies"))
    line(f"{name}: sizes and names", tool(*where, "-a", "-d", "0", "-c", "unique-deps-names", "-w", "silence")[1])
    line(f"{name}: reverse text", tool(*where, "-r", "-w", "silence")[1])


def lock(case, *entries, args=()):
    path = WORK / "pylock.toml"
    text = 'lock-version = "1.0"\n[[packages]]\nname = "root"\nversion = "1"\ndependencies = [{name = "guarded"}]\n'
    for version, marker in entries:
        text += f"[[packages]]\nname = \"guarded\"\nversion = \"{version}\"\nmarker = '{marker}'\n"
    path.write_text(text)
    line(f"lock, {case}", tool("from-lock", path, *args)[:2])


lock("in and not in, two versions", ("1", '"a" in dependency_groups'), ("2", '"a" not in dependency_groups'))
lock("extra with a group", ("1", 'extra == "x" and "a" in dependency_groups'))
lock("extra alone", ("1", 'extra == "x"'))
lock("and( without a space", ("1", '"a" in dependency_groups and(python_version < "3")'))
lock("not in extras", ("1", '"a" not in extras and python_version < "3"'))
lock("group over several lines", ("1", '"a"   in   dependency_groups   and python_version < "3"'))
