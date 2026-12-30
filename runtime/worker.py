"""Single-file runner. The CLI streams this code and one request over SSH."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

LABEL = "io.kiteyard.workspace"
PREFIX = "kiteyard-data-"


def pod(*args):
    return subprocess.check_output(["podman", *args], text=True, timeout=30).strip()


def check_runtime():
    info = json.loads(pod("info", "--format", "json"))
    host = info["host"]
    if not host["security"]["rootless"] or host["cgroupVersion"] != "v2":
        raise ValueError("Use rootless Podman under a non-root login with cgroups v2.")
    version = info["version"]["Version"]
    if tuple(map(int, version.split(".")[:2])) < (4, 9):
        raise ValueError("Podman 4.9 or newer is required.")
    return version


def workspace(name, create):
    if not re.fullmatch("[a-z][a-z0-9-]{0,39}", name):
        raise ValueError("Invalid workspace name.")
    volume = PREFIX + name
    if create:
        pod("volume", "create", "--ignore", "--label", f"{LABEL}={name}", volume)
    info = json.loads(pod("volume", "inspect", volume))[0]
    if (info.get("Labels") or {}).get(LABEL) != name or info["Driver"] != "local" or info.get("Options"):
        raise ValueError("Refusing to use an unrelated or externally mounted volume.")
    return volume


def command(manifest, source, secret_dir, volume):
    cmd = [
        "podman", "run", "--rm", "-i", "--pull=missing",
        "--read-only", "--read-only-tmpfs=false", "--cap-drop=all",
        "--security-opt=no-new-privileges", "--userns=keep-id:uid=1000,gid=1000",
        "--user=1000:1000", "--image-volume=ignore", "--http-proxy=false",
        "--log-driver=none", "--pids-limit=64", "--cpus=1", "--memory=512m",
        "--timeout=" + str(manifest["timeout"]), "--stop-timeout=3",
        "--network=" + ("private" if manifest["network"] else "none"),
        "--tmpfs=/tmp:rw,nosuid,nodev,size=64m,mode=1777",
        "--env=HOME=/tmp", "--workdir=/workspace", "--volume=" + str(source) + ":/agent:ro,Z",
    ]
    if volume:
        # A second writer to the same workspace fails at container creation.
        cmd += ["--name=" + volume, "--volume=" + volume + ":/workspace:U,nocopy"]
    else:
        cmd += ["--tmpfs=/workspace:rw,nosuid,nodev,size=64m,mode=1777"]
    if secret_dir:
        cmd += ["--volume=" + str(secret_dir) + ":/run/secrets:ro,Z"]
    entrypoint, *args = manifest["command"]
    return cmd + ["--entrypoint", entrypoint, manifest["image"], *args]


def run(request):
    name = request.get("workspace")
    volume = workspace(name, True) if name else None
    # Only materialize the submitted files. Secrets live in memory on the target.
    with tempfile.TemporaryDirectory(prefix="kiteyard-") as src, \
            tempfile.TemporaryDirectory(prefix="kiteyard-", dir="/dev/shm") as tmp:
        for rel, data in request["files"].items():
            if Path(rel).is_absolute() or ".." in Path(rel).parts:
                raise ValueError("Unsafe source path.")
            dest = Path(src, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(base64.b64decode(data, validate=True))
            dest.chmod(0o755 if rel in request["executable"] else 0o644)
        for key, value in request["secrets"].items():
            if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", key):
                raise ValueError("Invalid secret name.")
            secret = Path(tmp, key)
            secret.write_text(value, encoding="utf-8")
            secret.chmod(0o400)
        cmd = command(request["manifest"], src, tmp if request["secrets"] else None, volume)
        data = base64.b64decode(request["input"], validate=True)
        # conmon enforces the container timeout even after the SSH client exits.
        return subprocess.run(cmd, input=data).returncode


def main():
    request = json.load(sys.stdin.buffer)
    version = check_runtime()
    action = request["action"]
    if action == "doctor":
        print(f"Ready · rootless Podman {version} · cgroups v2")
    elif action == "workspaces":
        names = pod("volume", "ls", "--filter", "label=" + LABEL, "--format", "{{.Name}}")
        for volume in names.splitlines():
            if volume.startswith(PREFIX):
                print(volume[len(PREFIX):])
    elif action == "forget":
        name = request["workspace"]
        pod("volume", "rm", workspace(name, False))
        print("Removed workspace", name)
    elif action == "run":
        return run(request)
    else:
        raise ValueError("Unknown action.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"kiteyard runner: {exc}")
