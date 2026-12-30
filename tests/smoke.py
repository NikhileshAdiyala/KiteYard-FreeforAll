"""Opt-in integration test against the local rootless runtime. No cloud calls."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
ws = "smoke-" + secrets.token_hex(8)


def run(*args, data=b"", success=True):
    p = subprocess.run([root / "kiteyard", *args], input=data, capture_output=True, timeout=120,
                       env=dict(os.environ, KY_TEST_VALUE="dummy-only"))
    if success != (p.returncode == 0):
        raise RuntimeError(f"{args}: {p.returncode} {p.stderr.decode()}")
    return p.stdout


print(run("doctor").decode().strip())
scope = root / "examples" / "scope"
assert (scope / "internal.py").is_file()
assert json.loads(run("run", scope)) == {
    "operation": "quote",
    "visible_files": ["check.py", "contract.json"],
    "implementation_visible": False,
    "contract_writable": False,
}
job = root / "examples" / "inbox"
tickets = (job / "tickets.json").read_bytes()
try:
    first = json.loads(run("run", job, "--workspace", ws, data=tickets))
    assert [x["queue"] for x in first] == ["on-call", "billing", "general"]
    assert json.loads(run("run", job, "--workspace", ws, data=tickets)) == []
    assert ws in run("workspaces").decode().splitlines()
    assert json.loads(run("run", job, data=tickets)) == first
finally:
    if ws in run("workspaces").decode().splitlines():
        run("forget", ws, "--confirm", ws)
assert ws not in run("workspaces").decode().splitlines()

with tempfile.TemporaryDirectory() as folder:
    agent = Path(folder) / "custom"
    run("init", agent)
    (agent / "agent.py").write_text('''import os, sys, socket
from pathlib import Path
assert os.getuid() == 1000 and os.getgid() == 1000
assert list(socket.if_nameindex()) == [(1, "lo")]
assert "KY_TEST_VALUE" not in os.environ
assert Path("/run/secrets/KY_TEST_VALUE").read_text() == "dummy-only"
assert not os.access("/agent/agent.py", os.W_OK)
assert Path("/sys/fs/cgroup/memory.max").read_text().strip() == str(512*1024*1024)
assert Path("/sys/fs/cgroup/pids.max").read_text().strip() == "64"
sys.stdout.buffer.write(sys.stdin.buffer.read())
''')
    data = bytes(range(256)) * 1024
    assert run("run", agent, "--secret", "KY_TEST_VALUE", data=data) == data
    spec = json.loads((agent / "agent.json").read_text())
    spec.update(network=True)
    (agent / "agent.json").write_text(json.dumps(spec))
    run("run", agent, success=False)
    (agent / "agent.py").write_text('import socket; print(len(socket.if_nameindex()))')
    assert int(run("run", agent, "--allow-network")) > 1
    spec.update(network=False, timeout=1)
    (agent / "agent.json").write_text(json.dumps(spec))
    (agent / "agent.py").write_text('import time; time.sleep(10); print("overran")')
    assert run("run", agent, success=False) == b""
print("Passed · workspace isolation, persistence, cleanup, limits, secrets, binary I/O, network and timeout")
