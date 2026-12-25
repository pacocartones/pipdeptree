"""Run the real pipdeptree on small environments and locks. Usage: probe.py PIPDEPTREE WORKDIR LOCKS."""
import itertools
import json
import random
import re
import subprocess
import sys
from pathlib import Path

from packaging.markers import InvalidMarker, Marker

sys.stdout.reconfigure(encoding="utf-8")
EXE, WORK, LOCKS = str(Path(sys.argv[1]).absolute()), Path(sys.argv[2]).absolute(), Path(sys.argv[3]).absolute()
WORK.mkdir(parents=True, exist_ok=True)


def tool(*args):
    result = subprocess.run([EXE, *map(str, args)], capture_output=True, text=True, encoding="utf-8")
    return result.returncode, result.stdout, result.stderr


def line(case, value):
    print(f"{case}\t{json.dumps(value, ensure_ascii=False)}", flush=True)


def names(*args):
    code, out, err = tool(*args, "-o", "json")
    try:
        return [code, sorted(e["package"]["key"] for e in json.loads(out)), "Cyclic" in err]
    except ValueError:
        return [code, out[:200], err[-300:]]


def site(name, packages):
    root = WORK / name
    for package, requires in packages.items():
        folder = root / f"{package}-1.dist-info"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {package}\nVersion: 1\n" + "".join(f"Requires-Dist: {r}\n" for r in requires)
        )
    return ["--path", root]


# --- a package that requests its own extra
SELF = ["array; extra == 'array'", "dask[array]; extra == 'complete'"]
SITES = {
    "self": {"app": ["dask[complete]"], "dask": SELF, "array": []},
    "two apps": {"app": ["dask[complete]"], "other": ["dask"], "dask": SELF, "array": []},
    "two self extras": {"app": ["dask[complete,more]"], "dask": [*SELF, "dask[array]; extra == 'more'"], "array": []},
    "spelled Dask": {"app": ["dask[complete]"], "dask": [SELF[0], "Dask[Array]; extra == 'complete'"], "array": []},
    "self conflict": {"app": ["dask[complete]"], "dask": [SELF[0], "dask[array]>2; extra == 'complete'"], "array": []},
    "no extra": {"app": ["dask"], "dask": ["dask", "array"], "array": []},
    "ring": {"app": ["dask[complete]"], "dask": SELF, "array": ["dask"]},
    "plain": {"app": ["dask"], "dask": ["array"], "array": []},
    "no metadata": {"app": ["dask[complete]", "ghost"], "dask": SELF, "array": []},
}
for name, packages in SITES.items():
    where = site(name.replace(" ", "-"), packages)
    for mode in ("suppress", "fail", "silence"):
        line(f"{name}: -w {mode}", names(*where, "-w", mode))
        line(f"{name}: -w {mode} --exclude app --exclude-dependencies", names(*where, "-w", mode, "-e", "app", "--exclude-dependencies"))
    line(f"{name}: summary", tool(*where, "-w", "silence", "--summary", "-o", "json")[1].split())
    line(f"{name}: summary -p", tool(*where, "-w", "silence", "-p", "dask[complete]", "--summary", "-o", "json")[1].split())
    for extras in ("none", "active"):
        line(f"{name}: --extras {extras} --exclude app", names(*where, "--extras", extras, "-e", "app", "--exclude-dependencies"))
    line(f"{name}: unique", tool(*where, "-a", "-d", "0", "-w", "silence", "-c", "unique-deps-count,unique-deps-names,unique-deps-size")[1])
    line(f"{name}: text", tool(*where, "-w", "silence")[1])

# --- lock markers, named
ENTRY = "[[packages]]\nname = \"{}\"\nversion = \"{}\"\nmarker = '''{}'''\n"


def lock(entries, dependencies=""):
    path = WORK / "pylock.toml"
    text = f'lock-version = "1.0"\n[[packages]]\nname = "root"\nversion = "1"\ndependencies = [{dependencies}]\n'
    path.write_text(text + "".join(ENTRY.format(*entry) for entry in entries), encoding="utf-8")
    return path


OFF = 'python_version < "3"'
NAMED = {
    "empty": "",
    "blank": "   ",
    "only parentheses": "()",
    "open parenthesis": f'("a" in extras and {OFF}',
    "closing parenthesis": f'"a" in extras) and {OFF}',
    "no operator": f'"a" in extras {OFF}',
    "two operators": f'"a" in extras and and {OFF}',
    "trailing and": f'{OFF} and "a" in extras and',
    "open quote": f'"a in extras and {OFF}',
    "mixed quotes": f'"a\' in extras and {OFF}',
    "empty name": f'"" in extras and {OFF}',
    "quote in a name": f'"it\'s" in dependency_groups and {OFF}',
    "keyword in a name": f'"a and b" in dependency_groups and {OFF}',
    "parenthesis in a name": f'"a) or (b" in dependency_groups and {OFF}',
    "name to normalize": f'"My_Group.X" in dependency_groups and {OFF}',
    "not ASCII": f'"gr\u00fcn" in dependency_groups and {OFF}',
    "no space before in": f'"a"in extras and {OFF}',
    "no space before not": f'"a"not in extras and {OFF}',
    "tab": f'"a"\tnot\tin\textras and {OFF}',
    "newline": f'"a" in extras\nand {OFF}',
    "notin": f'"a" notin extras and {OFF}',
    "upper case": f'"a" IN extras and {OFF}',
    "reversed": f'extras in "a" and {OFF}',
    "equal": f'extras == "a" and {OFF}',
    "a name twice": f'"a" in extras and "a" in extras and {OFF}',
    "nested": f'((("a" in extras)) and (({OFF})))',
    "and without a space": f'"a" in extras and({OFF})',
    "or and and": f'"a" in extras or "b" in extras and {OFF}',
    "group or off": f'("a" in extras or "b" in dependency_groups) and ({OFF})',
    "platform list": f'"linux" in sys_platform and "a" in extras and {OFF}',
    "ignored comparison": f'os_name ~= "posix" and "a" in extras and {OFF}',
    "suffix": f'"a" in extras_x and {OFF}',
}
path = lock([(f"p{i}", "1", marker) for i, marker in enumerate(NAMED.values())])
code, out, err = tool("from-lock", path, "-o", "json")
kept = {e["package"]["key"] for e in json.loads(out)} if out else set()
line("named markers: exit", [code, err])
for i, (case, marker) in enumerate(NAMED.items()):
    try:
        parsed = Marker(marker)
        oracle = any(
            parsed.evaluate({"extras": set(x), "dependency_groups": set(g)}, context="lock_file")
            for n in range(3) for m in range(3)
            for x in itertools.combinations(("a", "b"), n)
            for g in itertools.combinations(("a", "b", "my-group-x", "it's"), m)
        )
    except InvalidMarker:
        oracle = "invalid"
    except Exception as error:  # noqa: BLE001
        oracle = type(error).__name__
    line(f"marker, {case}", ["kept" if f"p{i}" in kept else "dropped", "packaging:", oracle])

# --- lock markers, random, against packaging
rng = random.Random(167)
ATOMS = [
    *(f'"{n}" {op} {v}' for n in "ab" for op in ("in", "not in") for v in ("extras", "dependency_groups")),
    "'a' in dependency_groups", 'python_version < "3"', 'python_version >= "3"',
    'sys_platform == "win32"', 'sys_platform != "win32"', 'os_name == "posix"',
]


def expression(depth):
    if depth == 0 or rng.random() < 0.25:
        return rng.choice(ATOMS)
    text = f" {rng.choice(['and', 'or'])} ".join(expression(depth - 1) for _ in range(rng.randint(2, 3)))
    return f"({text})" if rng.random() < 0.6 else text


SETS = [c for n in range(3) for c in itertools.combinations("ab", n)]
randoms = [expression(3) for _ in range(1500)]
code, out, err = tool("from-lock", lock([(f"r{i}", "1", m) for i, m in enumerate(randoms)]), "-o", "json")
kept = {e["package"]["key"] for e in json.loads(out)}
wrong_kept = wrong_dropped = dropped = 0
for i, marker in enumerate(randoms):
    parsed = Marker(marker)
    expected = any(parsed.evaluate({"extras": set(x), "dependency_groups": set(g)}, context="lock_file") for x in SETS for g in SETS)
    got = f"r{i}" in kept
    dropped += not expected
    if got != expected:
        wrong_kept += got
        wrong_dropped += expected
line("random markers", {"exit": code, "all": len(randoms), "no choice keeps": dropped, "kept against packaging": wrong_kept, "dropped against packaging": wrong_dropped})

# --- the price
for label, marker in (("group and off", f'"a" in dependency_groups and {OFF}'), ("off", OFF)):
    path = lock([("guarded", "2", marker)], '{name = "guarded"}')
    line(f"required entry, {label}", tool("from-lock", path, "--warn", "fail")[:2])
two = [("guarded", "2", f'"a" in dependency_groups and {OFF}'), ("guarded", "1", '"a" in dependency_groups')]
line("required entry, two versions", tool("from-lock", lock(two, '{name = "guarded"}'), "--warn", "fail")[:2])
for path in sorted(LOCKS.glob("*.toml")):
    code, out, err = tool("from-lock", path, "-o", "json")
    found = [e["package"]["key"] for e in json.loads(out)]
    code, _, err = tool("from-lock", path, "--warn", "fail")
    text = re.findall(r"\s+- (\S+) \[", err)
    line(f"real lock {path.stem}", {"packages": len(found), "colorama": "colorama" in found, "warn fail": code, "missing": sorted(set(text))})
