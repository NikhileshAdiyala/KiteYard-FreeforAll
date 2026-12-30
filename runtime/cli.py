"""KiteYard CLI. Agent code and credentials travel only over stdin."""
import argparse
import base64
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

from . import aws

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "docker.io/library/python@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e"
MAX_BYTES = 4 * 1024 * 1024
STARTER = '''"""Replace this file with your own job. Use /workspace for state."""
from pathlib import Path
import sys

task = sys.stdin.read().strip()
counter = Path("/workspace/runs")
number = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(number))
print(f"Run {number} · {task or 'Ready for a task'}")
'''


def init(path):
    path.mkdir(parents=True, exist_ok=False)
    spec = dict(image=IMAGE, command=["python", "-I", "-B", "/agent/agent.py"],
                files=["agent.py"], timeout=60, network=False)
    (path / "agent.json").write_text(json.dumps(spec, indent=2) + "\n")
    (path / "agent.py").write_text(STARTER, encoding="utf-8")
    print(f"Created {path}. Edit agent.py, then run ./kiteyard run {shlex.quote(str(path))}")


def read_file(root, rel, limit):
    if not isinstance(rel, str) or not re.fullmatch(r"[a-zA-Z0-9_+./ -]{1,240}", rel):
        raise ValueError("Use a relative filename, with one entry per file.")
    path = root
    for part in rel.split("/"):
        if not part or part.startswith(".") or part.lower().endswith((".pem", ".key")):
            raise ValueError(f"Hidden, key or unsafe path refused: {rel}")
        path /= part
        if path.is_symlink():
            raise ValueError(f"Symlink refused: {rel}")
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"Expected one regular file, without links: {rel}")
    with path.open("rb") as source:
        content = source.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Bundle too large. Put dependencies into the container image.")
    return content, bool(path.stat().st_mode & 0o111)


def encode(data):
    return base64.b64encode(data).decode("ascii")


def bundle(root, allow_network, secrets):
    spec = json.loads(read_file(root, "agent.json", 65536)[0])
    if not isinstance(spec, dict) or set(spec) != {"image", "command", "files", "network", "timeout"}:
        raise ValueError("agent.json requires exactly image, command, files, timeout and network.")
    image = spec["image"]
    if not isinstance(image, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9.-]*(?::[0-9]+)?/[a-z0-9][a-z0-9._/-]*"
        r"(?::[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}|@sha256:[a-f0-9]{64})", image
    ) or "." not in image.split("/")[0] and image.split("/")[0].split(":")[0] != "localhost":
        raise ValueError("Use a fully qualified image with an explicit tag or sha256 digest.")
    args = spec["command"]
    if not isinstance(args, list) or not args or not all(
        isinstance(a, str) and a and "\0" not in a for a in args
    ) or not re.fullmatch(r"[a-zA-Z0-9_./+][-a-zA-Z0-9_./+]*", args[0]):
        raise ValueError("command must be an array starting with one executable.")
    if type(spec["timeout"]) is not int or not 1 <= spec["timeout"] <= 1800:
        raise ValueError("timeout must be 1–1800 seconds.")
    if type(spec["network"]) is not bool:
        raise ValueError("network must be true or false.")
    if spec["network"] and not allow_network:
        raise ValueError("This agent requests outbound access. Review it before using --allow-network.")
    files = spec["files"]
    if not isinstance(files, list) or len(files) > 128:
        raise ValueError("files must be a list of at most 128 relative filenames.")
    request = dict(manifest=spec, files={}, executable=[], secrets={})
    remaining = MAX_BYTES
    for rel in files:
        data, executable = read_file(root, rel, remaining)
        if rel in request["files"]:
            raise ValueError(f"Duplicate file: {rel}")
        remaining -= len(data)
        request["files"][rel] = encode(data)
        if executable:
            request["executable"].append(rel)
    for key in secrets:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", key) or not os.environ.get(key):
            raise ValueError("Specify --secret NAME for a nonempty uppercase environment variable.")
        value = os.environ[key]
        if len(value.encode()) > 16384 or len(request["secrets"]) >= 16:
            raise ValueError("Use at most 16 secrets of 16 KiB each.")
        request["secrets"][key] = value
    return request


def ssh_command(host, options, size):
    if not re.fullmatch(r"(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]*@)?[a-zA-Z0-9][a-zA-Z0-9_.-]*", host):
        raise ValueError("Use [user@]hostname or an SSH config alias.")
    loader = f"import sys;exec(compile(sys.stdin.buffer.read({size}),'kiteyard-worker','exec'))"
    return ["ssh", "-T", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes",
            "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no",
            "-o", "ConnectTimeout=15", *options, host, "python3 -I -c " + shlex.quote(loader)]


def dispatch(opts, request):
    worker = ROOT / "runtime" / "worker.py"
    payload = json.dumps(request, separators=(",", ":")).encode()
    # Avoid passing even explicitly selected secrets to local helper processes.
    env = os.environ.copy()
    for key in request.get("secrets", {}):
        env.pop(key, None)
    if not opts.ssh and not opts.aws:
        return subprocess.run([sys.executable, "-I", str(worker)], input=payload, env=env).returncode
    if opts.ssh and opts.region:
        raise ValueError("--region only applies to AWS.")
    target = aws.connection(opts.aws, opts.region) if opts.aws else nullcontext((opts.ssh, []))
    with target as (host, options):
        if opts.identity:
            options += ["-o", "IdentitiesOnly=yes", "-i", str(opts.identity.expanduser())]
        code = worker.read_bytes()
        cmd = ssh_command(host, options, len(code))
        return subprocess.run(cmd, input=code + payload, env=env).returncode


def parser():
    p = argparse.ArgumentParser(prog="kiteyard", description="Run your own agent locally or on a dedicated VM.")
    commands = p.add_subparsers(dest="action", required=True)
    commands.add_parser("init", help="scaffold an editable agent").add_argument("path", type=Path)
    for name, help_text in [
        ("run", "send a job to a fresh sandbox and stream the result"),
        ("doctor", "check the target runtime"),
        ("workspaces", "list persistent workspaces on the target"),
        ("forget", "permanently remove a named workspace"),
    ]:
        sub = commands.add_parser(name, help=help_text)
        hosts = sub.add_mutually_exclusive_group()
        hosts.add_argument("--ssh", metavar="USER@HOST", help="Linux host with a verified SSH key")
        hosts.add_argument("--aws", metavar="NAME", help="VM created with kiteyard up")
        sub.add_argument("--region", help="AWS region, defaults to your AWS CLI configuration")
        sub.add_argument("--identity", type=Path, help="SSH private key path for a remote target")
        if name == "run":
            sub.add_argument("path", type=Path, help="folder containing agent.json")
            sub.add_argument("--workspace", metavar="NAME", type=aws.name, help="retain /workspace between jobs")
            sub.add_argument("--allow-network", action="store_true", help="permit requested outbound access")
            sub.add_argument("--secret", metavar="NAME", action="append", default=[],
                             help="mount a specified environment value at /run/secrets/NAME")
            sub.add_argument("--check", action="store_true", help="inspect the bundle locally without running it")
        if name == "forget":
            sub.add_argument("workspace", type=aws.name)
            sub.add_argument("--confirm", required=True, metavar="NAME")
    aws.add_commands(commands)
    return p


def main():
    opts = parser().parse_args()
    try:
        if opts.action == "init":
            init(opts.path)
            return 0
        if opts.action in aws.COMMANDS:
            aws.manage(opts)
            return 0
        if not opts.aws and (opts.region or (not opts.ssh and opts.identity)):
            raise ValueError("Select a remote target explicitly. Use --region only with --aws.")
        request = {"action": opts.action}
        if opts.action == "forget":
            if opts.workspace != opts.confirm:
                raise ValueError("Repeat the workspace name after --confirm.")
            request["workspace"] = opts.workspace
        if opts.action == "run":
            request.update(bundle(opts.path, opts.allow_network or opts.check, opts.secret))
            if opts.check:
                print(json.dumps(request["manifest"], indent=2))
                return 0
            data = b"" if sys.stdin.isatty() else sys.stdin.buffer.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("Job input exceeds 4 MiB.")
            request.update(input=encode(data), workspace=opts.workspace)
        return dispatch(opts, request)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print("kiteyard:", exc, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
