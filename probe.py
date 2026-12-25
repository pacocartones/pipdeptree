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


def venv(name, *requirements):
    root = WORK / name
    must("uv", "venv", "-q", "--python", "3.15", root)
    if requirements:
        must("uv", "pip", "install", "-q", "--python", root / "bin/python", *requirements)
    return ["--python", root / "bin/python"]


def project(name, *lines, git=False):
    root = WORK / "projects" / name
    root.mkdir(parents=True)
    (root / "pyproject.toml").write_text(
        "\n".join(["[build-system]", 'requires = ["setuptools"]', 'build-backend = "setuptools.build_meta"',
                   "[project]", f'name = "{name}"', 'version = "1"', *lines]) + "\n"
    )
    (root / f"{name.replace('-', '_')}.py").write_text("")
    if git:
        for args in (["init", "-q", "--object-format=sha1"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "one"],
                     ["remote", "add", "origin", "https://example.com/demo.git"]):
            must("git", *args, cwd=root)
    return root


def compare(case, where):
    """The same edges must come out of every format."""
    flat = json.loads(tool(*where, "-o", "json", "-w", "silence")[1])
    edges = {(e["package"]["key"], d["key"]) for e in flat for d in e["dependencies"]}
    nodes = {e["package"]["key"] for e in flat}
    found = {}
    sbom = json.loads(tool(*where, "-o", "cyclonedx-json")[1])
    key = {c["bom-ref"]: c["purl"].split("/")[1].split("@")[0] for c in sbom["components"]}
    found["sbom"] = {(key[d["ref"]], key[c]) for d in sbom["dependencies"] for c in d["dependsOn"]}

    tree_edges, roots = set(), set()

    def walk(entry):
        for child in entry["dependencies"]:
            tree_edges.add((entry["key"], child["key"]))
            walk(child)

    for entry in json.loads(tool(*where, "-o", "json-tree")[1]):
        roots.add(entry["key"])
        walk(entry)
    found["json-tree"] = tree_edges
    dot = tool(*where, "-o", "graphviz-dot")[1]
    found["dot"] = {tuple(p.strip('"') for p in m) for m in re.findall(r'^\t(\S+) -> (\S+) \[', dot, re.M)}
    reverse = json.loads(tool(*where, "-r", "-o", "json")[1])
    found["reverse json"] = {(d["key"], e["package"]["key"]) for e in reverse for d in e["dependencies"]}
    text = tool(*where, "-o", "text", "-w", "silence")[1].splitlines()
    text_roots = {re.sub(r"[-_.]+", "-", l.split("==")[0]).lower() for l in text if re.match(r"[\w\"]", l)}
    problems = {name: sorted(map(list, edges ^ got)) for name, got in found.items() if got != edges}
    if text_roots != roots:
        problems["roots"] = sorted(text_roots ^ roots)
    line(f"{case}: formats", problems or f"agree, {len(nodes)} packages, {len(edges)} edges")


def summary(case, where, *extra):
    data = json.loads(tool(*where, "--summary", "-o", "json", *extra)[1])
    keys = ("total_packages", "direct_dependencies", "transitive_dependencies", "max_depth", "cyclic_dependencies")
    line(f"{case}: summary", [data[k] for k in keys])


def unique(case, where, package):
    code, out, _ = tool(*where, "-p", package, "-d", "0", "-c", "unique-deps-count,unique-deps-names", "-w", "silence")
    line(f"{case}: unique of {package}", out.strip())


def excluded(case, where, package):
    out = tool(*where, "-e", package, "--exclude-dependencies", "-o", "json")[1]
    line(f"{case}: --exclude {package} --exclude-dependencies", " ".join(sorted(e["package"]["key"] for e in json.loads(out))))


def both(case, where, *packages):
    compare(case, where)
    summary(case, where)
    for package in packages:
        unique(case, where, package)
        excluded(case, where, package)


print(f"version\t{tool('--version')[1].strip()}")

# Everyday environments.
plain = venv("plain", "requests==2.32.3", "flask==3.1.0")
both("plain", plain, "flask", "requests")
line("plain: text", tool(*plain, "-p", "requests")[1])
extra = venv("extra", "requests[socks]==2.32.3")
both("extra", extra, "requests")

# A package that requests its own extra, from PyPI.
app = project("app", 'dependencies = ["dask[complete]"]')
dask = venv("dask", app)
both("dask", dask, "app", "dask")
summary("dask alone (-p)", dask, "-p", "dask[complete]")
code, _, err = tool(*dask, "-w", "fail")
line("dask: --warn fail", [code, re.findall(r"=> .*|\[required.*", err)[:4]])

frame_app = project("frame-app", 'dependencies = ["dask[dataframe]"]')
frame = venv("frame", frame_app)
both("dask[dataframe]", frame, "frame-app", "dask")
summary("dask[dataframe] alone (-p)", frame, "-p", "dask[dataframe]")
summary("dask[dataframe] alone (uninstalled app)", frame, "-e", "frame-app", "-p", "dask[dataframe]")

# Hand-made metadata.
SELF = ["Name: dask", "Version: 1", "Requires-Dist: array; extra == 'array'", "Requires-Dist: dask[array]; extra == 'complete'"]
fake = {"app-1.dist-info": ["Name: app", "Version: 1", "Requires-Dist: dask[complete]"], "dask-1.dist-info": SELF,
        "array-1.dist-info": ["Name: array", "Version: 1"]}
both("self extra", ["--path", site("self", fake)], "app", "dask")
shared = dict(fake, **{"other-1.dist-info": ["Name: other", "Version: 1", "Requires-Dist: dask"]})
both("self extra, shared", ["--path", site("shared", shared)], "app", "other")
only = {k: v for k, v in fake.items() if k != "app-1.dist-info"}
only_path = ["--path", site("only", only)]
both("self extra, top level", only_path, "dask")
for mode in ("none", "active"):
    summary(f"self extra, top level, --extras {mode}", only_path, "-x", mode)
plain_self = {"s-1.dist-info": ["Name: s", "Version: 1", "Requires-Dist: s", "Requires-Dist: t"],
              "t-1.dist-info": ["Name: t", "Version: 1"], "u-1.dist-info": ["Name: u", "Version: 1", "Requires-Dist: s"]}
both("requires itself", ["--path", site("plain-self", plain_self)], "u", "s")
cycle = {"entry-1.dist-info": ["Name: entry", "Version: 1", "Requires-Dist: head"],
         "head-1.dist-info": ["Name: head", "Version: 1", "Requires-Dist: back"],
         "back-1.dist-info": ["Name: back", "Version: 1", "Requires-Dist: head"]}
both("cycle", ["--path", site("cycle", cycle)], "entry", "head")
missing = {"a-1.dist-info": ["Name: a", "Version: 1", "Requires-Dist: ghost>=2", "Requires-Dist: b[x]"],
           "b-1.dist-info": ["Name: b", "Version: 1", "Requires-Dist: phantom; extra == 'x'"], "empty-1.dist-info": None}
missing_path = ["--path", site("missing", missing)]
both("missing", missing_path, "a")
line("missing: stderr", tool(*missing_path)[2].replace("\n", " | "))
first = site("two-a", {"Foo_Bar-1.dist-info": ["Name: Foo_Bar", "Version: 1", "Requires-Dist: Child.Name"],
                       "child_name-1.dist-info": ["Name: child_name", "Version: 1"]})
second = site("two-b", {"foo.bar-2.dist-info": ["Name: foo.bar", "Version: 2"]})
two = ["--path", first, "--path", second]
compare("two spellings", two)
line("two spellings: output", (lambda r: [r[1], r[2]])(tool(*two)))

# Editable and VCS installs against uv's own freeze.
plain_project, git_project = project("noversion"), project("with-git", git=True)
sub = git_project / "pkgs" / "inner"
sub.mkdir(parents=True)
(sub / "pyproject.toml").write_text((plain_project / "pyproject.toml").read_text().replace("noversion", "inner-pkg"))
(sub / "inner_pkg.py").write_text("")
installs = venv("installs", "-e", plain_project, "-e", git_project, "-e", sub,
                "git+https://github.com/pallets/markupsafe.git@297fc8e356e6836a62087949245d09a28e9f1b13")
compare("installs", installs)
hide = lambda text: re.sub(r"@[0-9a-f]{40}#egg", "@COMMIT#egg", text)
line("installs: freeze", hide(tool(*installs, "-o", "freeze", "-w", "silence")[1]))
line("installs: uv freeze", hide(must("uv", "pip", "freeze", "--python", installs[1])))

# Locks.
LOCKS = {
    "win32 in a group": '"test" in dependency_groups and sys_platform == "win32"',
    "win32 in two groups": '("docs" in dependency_groups or "test" in dependency_groups) and sys_platform == "win32"',
    "linux in a group": '"test" in dependency_groups and sys_platform == "linux"',
    "group only": '"test" in dependency_groups',
    "extra only": '"socks" in extras',
    "group or win32": '"test" in dependency_groups or sys_platform == "win32"',
    "not in a group": '"test" not in dependency_groups and sys_platform == "win32"',
    "win32 only": 'sys_platform == "win32"',
    "no space": '"test"in dependency_groups and sys_platform=="win32"',
    "group name with and": '"a and b" in dependency_groups and sys_platform == "win32"',
    "unknown name": '"test" in groups and sys_platform == "win32"',
    "empty": "",
    "extra ==": 'extra == "socks" and "test" in dependency_groups',
}
for name, marker in LOCKS.items():
    lock = WORK / "pylock.toml"
    lock.write_text('lock-version = "1.0"\n[[packages]]\nname = "root"\nversion = "1"\ndependencies = [{name = "guarded"}]\n'
                    f"[[packages]]\nname = \"guarded\"\nversion = \"2\"\nmarker = '{marker}'\n")
    code, out, err = tool("from-lock", lock, "-w", "fail")
    line(f"lock, {name}", [code, out, err.count("installed: ?")])
split = WORK / "split.toml"
split.write_text('lock-version = "1.0"\n[[packages]]\nname = "root"\nversion = "1"\ndependencies = [{name = "numpy"}]\n'
                 + "".join(f"[[packages]]\nname = \"numpy\"\nversion = \"{v}\"\nmarker = '\"default\" in dependency_groups and python_version {op} \"3.11\"'\n"
                           for v, op in (("2.3", ">="), ("2.2", "<"))))
code, out, err = tool("from-lock", split)
line("lock, one package per Python version", [code, out])
# A second evaluator: packaging, with every group and extra of the lock selected.
venv("oracle", "packaging>=25")
ORACLE = """
import sys, tomllib, json
from packaging.markers import Marker
from packaging.utils import canonicalize_name
lock = tomllib.load(open(sys.argv[1], "rb"))
env = {"extras": frozenset(lock.get("extras", [])), "dependency_groups": frozenset(lock.get("dependency-groups", []) + lock.get("default-groups", []))}
print(json.dumps(sorted(canonicalize_name(p["name"]) for p in lock["packages"] if "marker" not in p or Marker(p["marker"]).evaluate(env, context="lock_file"))))
"""
for path in sorted(Path(sys.argv[3]).glob("*.toml")):
    expected = json.loads(must(WORK / "oracle/bin/python", "-c", ORACLE, path))
    got = sorted(e["package"]["key"] for e in json.loads(tool("from-lock", path, "-o", "json")[1]))
    line(f"real lock {path.stem}: against packaging", [len(expected), len(got), sorted(set(expected) ^ set(got))])
for path in sorted(Path(sys.argv[3]).glob("*.toml")):
    code, out, err = tool("from-lock", path, "-o", "json")
    names = [e["package"]["key"] for e in json.loads(out)] if code == 0 else []
    line(f"real lock {path.stem}", [code, len(names), [n for n in names if n in {"colorama", "pywin32-ctypes", "tzdata", "patchelf", "backports-tarfile", "atomicwrites"}], err[:200]])
    line(f"real lock {path.stem}: --warn fail", tool("from-lock", path, "-w", "fail")[0])
