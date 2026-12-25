"""Exit code and warnings of text output on small sites. Usage: probe.py PIPDEPTREE WORKDIR."""
import json
import subprocess
import sys
from pathlib import Path

EXE, WORK = str(Path(sys.argv[1]).absolute()), Path(sys.argv[2]).absolute()
SELF = ["array; extra == 'array'", "dask[array]; extra == 'complete'"]
SITES = {
    "self": {"app": ["dask[complete]"], "dask": SELF, "array": []},
    "self conflict": {"app": ["dask[complete]"], "dask": [SELF[0], "dask[array]>2; extra == 'complete'"], "array": []},
    "ring": {"app": ["dask[complete]"], "dask": SELF, "array": ["dask"]},
    "plain": {"app": ["dask"], "dask": ["array"], "array": []},
    "ghost": {"app": ["dask[complete]", "ghost"], "dask": SELF, "array": []},
}
for name, packages in SITES.items():
    root = WORK / name.replace(" ", "-")
    for package, requires in packages.items():
        folder = root / f"{package}-1.dist-info"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {package}\nVersion: 1\n" + "".join(f"Requires-Dist: {r}\n" for r in requires)
        )
    for args in ([], ["-e", "app", "--exclude-dependencies"], ["-r", "-e", "array", "--exclude-dependencies"], ["-c", "unique-deps-count"], ["--summary"], ["-p", "dask[complete]", "--summary"]):
        for mode in ("fail", "suppress"):
            r = subprocess.run([EXE, "--path", str(root), "-w", mode, *args], capture_output=True, text=True)
            warning = " | ".join(l.strip() for l in r.stderr.splitlines() if "=>" in l or "required" in l)
            print(f"{name}: -w {mode} {' '.join(args)}\t{json.dumps([r.returncode, warning])}")
