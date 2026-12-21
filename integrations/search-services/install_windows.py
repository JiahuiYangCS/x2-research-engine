"""Install pinned upstream services in user space. Requires Git, uv and the C venv."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import urllib.request
import zipfile

from local import BASE, NODE, PY

BASE.mkdir(parents=True, exist_ok=True)


def run(*args, cwd=BASE):
    subprocess.run(args, cwd=cwd, check=True)


def checkout(repo, folder, commit, *paths):
    dest = BASE / folder
    if not dest.exists():
        run("git", "init", folder)
        run("git", "remote", "add", "origin", "https://github.com/" + repo + ".git", cwd=dest)
    if not (dest / ".git").exists():
        raise SystemExit("Unexpected installation directory")
    if subprocess.run(["git", "cat-file", "-e", commit], cwd=dest, stderr=subprocess.DEVNULL).returncode:
        run("git", "fetch", "--depth=1", "origin", commit, cwd=dest)
    run("git", "checkout", commit, "--", *paths, cwd=dest)
    return dest


sear = checkout("searxng/searxng", "searxng", "7338ddb4683a620c534c4803b7c29dc091949131",
                "searx", "requirements.txt")
# pwd is POSIX-only and used solely for the optional Valkey diagnostic.
source = sear / "searx/valkeydb.py"
code = source.read_text(encoding="utf8").replace("import pwd", 'if os.name != "nt": import pwd')
code = code.replace("_pw = pwd.getpwuid(os.getuid())", 'if os.name == "nt": return False\n        _pw = pwd.getpwuid(os.getuid())')
source.write_text(code, encoding="utf8")
if not PY.exists():
    run("uv", "venv", "--python", "3.13", "searenv")
run("uv", "pip", "install", "--python", PY, "-r", sear / "requirements.txt", "waitress==3.0.2")

vane = checkout("ItzCrazyKns/Vane", "Vane", "81b04e803e4b286f5be6b4a937d4d5904542b298", ".")
if not NODE.exists():
    archive = BASE / "node-v22.22.0-win-x64.zip"
    urllib.request.urlretrieve("https://nodejs.org/dist/v22.22.0/" + archive.name, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != "c97fa376d2becdc8863fcd3ca2dd9a83a9f3468ee7ccf7a6d076ec66a645c77a":
        raise SystemExit("Node download failed integrity check.")
    with zipfile.ZipFile(archive) as z:
        z.extractall(BASE)
os.environ["PATH"] = str(NODE.parent) + os.pathsep + os.environ["PATH"]
os.environ["NEXT_TELEMETRY_DISABLED"] = "1"
run(NODE, NODE.parent / "node_modules/npm/bin/npm-cli.js", "install", "--prefix", ".", "yarn@1.22.22")
run(NODE, BASE / "node_modules/yarn/bin/yarn.js", "install", "--frozen-lockfile",
    "--registry", "https://registry.npmjs.org", cwd=vane)
run(NODE, "node_modules/next/dist/bin/next", "build", "--webpack", cwd=vane)
for folder in ("public", ".next/static"):
    shutil.copytree(vane / folder, vane / ".next/standalone" / folder, dirs_exist_ok=True)
shutil.copytree(vane / "drizzle", BASE / "runtime/drizzle", dirs_exist_ok=True)
