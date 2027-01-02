"""Build a shareable zip from files tracked by Git. Excludes local settings and runtime data."""
import argparse
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
PRIVATE_NAMES = {
    "config.json", "bot.log", "attacks.csv", "stats.json", "STOP", "LAST_STOP",
    "RESUME", "RESTART_GAME", "debug.png", "shot.png",
}


def allowed(name):
    p = PurePosixPath(name)
    if not p.parts or p.is_absolute() or ".." in p.parts:
        return False
    if p.name in PRIVATE_NAMES or p.name == ".env" or p.name.startswith(".env."):
        return False
    if any(part in {".git", "venv", ".venv", "__pycache__", "learn"} for part in p.parts):
        return False
    if p.parts[0] == "shots" or name.startswith("tests/out/"):
        return False
    if name.startswith(("templates/learned/", "templates/old/")):
        return False
    if p.suffix.lower() in {".log", ".bak", ".pyc", ".out", ".err", ".pem", ".key"}:
        return False
    return True


def build(output):
    result = subprocess.run(["git", "ls-files", "-z"], cwd=HERE, check=True, capture_output=True)
    names = [n for n in result.stdout.decode("utf-8").split("\0") if n and allowed(n)]
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(names):
            src = HERE / name
            if src.is_file() and not src.is_symlink():
                z.write(src, "GoldieBot/" + name)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", default=str(HERE.parent / "GoldieBot.zip"))
    args = parser.parse_args()
    print(build(args.output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
