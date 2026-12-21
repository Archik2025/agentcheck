"""Copy the scan code and the GitHub example into docs/, the web page's folder.

Run after changing agentcheck/spec.py or agentcheck/scan.py:  python scripts/build_site.py
The tests fail if the copies are out of date.
"""
import pathlib, shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
COPIES = {
    "agentcheck/spec.py": "docs/py/agentcheck/spec.py",
    "agentcheck/scan.py": "docs/py/agentcheck/scan.py",
    "specs/github.json": "docs/examples/github.json",
}

if __name__ == "__main__":
    for src, dst in COPIES.items():
        (ROOT / dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / src, ROOT / dst)
        print(f"{src} -> {dst}")
