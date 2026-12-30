"""Small CloudFormation adapter. No local state or private keys in the stack."""
import argparse
import base64
from contextlib import contextmanager
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time

TEMPLATE = Path(__file__).resolve().parents[1] / "infra" / "aws.yaml"
TAG = {"Key": "KiteYardKit", "Value": "vm-v1"}
COMMANDS = {
    "up": "preview or create an AWS sandbox VM",
    "status": "show the AWS stack and machine state",
    "sleep": "stop the VM, keeping the disk",
    "wake": "restart a stopped VM",
    "down": "delete the stack, VM and all its workspaces",
}


def name(value):
    if not re.fullmatch("[a-z][a-z0-9-]{0,39}", value):
        raise argparse.ArgumentTypeError("Use 1–40 lowercase letters, digits or hyphens, starting with a letter.")
    return value


def add_commands(commands):
    for action, help_text in COMMANDS.items():
        p = commands.add_parser(action, help=help_text, description=help_text)
        p.add_argument("name", type=name)
        p.add_argument("--region", help="defaults to your AWS CLI configuration")
        if action == "up":
            p.add_argument("--ip", required=True, type=ipaddress.IPv4Address,
                           help="your public IPv4 address for SSH, without a CIDR suffix")
            p.add_argument("--key", type=Path, default=Path("~/.ssh/id_ed25519.pub"),
                           help="public key file, default ~/.ssh/id_ed25519.pub")
        if action in ("up", "wake"):
            p.add_argument("--apply", action="store_true", help="start billable resources")
        if action in ("down", "sleep"):
            p.add_argument("--confirm", required=True, metavar="NAME")


def call(region, *args):
    cmd = ["aws", "--no-cli-pager", "--output", "json"]
    if region:
        cmd += ["--region", region]
    cmd.extend(args)
    output = subprocess.check_output(cmd, text=True, stdin=subprocess.DEVNULL)
    return json.loads(output) if output.strip() else {}


def stack(name, region):
    result = call(region, "cloudformation", "describe-stacks", "--stack-name", "kiteyard-" + name)
    item = result["Stacks"][0]
    if TAG not in item.get("Tags", []) or item["StackName"] != "kiteyard-" + name:
        raise ValueError("Refusing to manage a stack without the KiteYard ownership tag and name.")
    return item


def instance(item):
    for output in item.get("Outputs", []):
        if output["OutputKey"] == "InstanceId" and re.fullmatch(r"i-[0-9a-f]+", output["OutputValue"]):
            return output["OutputValue"]
    raise ValueError("VM is unavailable. Check CloudFormation events and the stack status.")


def machine(region, ident):
    data = call(region, "ec2", "describe-instances", "--instance-ids", ident)
    return data["Reservations"][0]["Instances"][0]


def host_key(output):
    # The AWS CLI may decode the base64 EC2 console blob for us.
    if "KITEYARD-READY" not in output:
        try:
            output = base64.b64decode(output).decode("utf-8", "replace")
        except ValueError:
            return None
    matches = re.findall(r"KITEYARD-READY (ssh-ed25519 [A-Za-z0-9+/]{68})(?=\s|$)", output)
    return matches[-1] if matches else None


def endpoint(region, ident, wait):
    deadline = time.monotonic() + wait
    while True:
        vm = machine(region, ident)
        if vm["State"]["Name"] not in ("pending", "running"):
            raise ValueError("VM is stopped or unavailable. Check status before using wake.")
        if vm.get("PublicIpAddress"):
            output = call(region, "ec2", "get-console-output", "--instance-id", ident, "--latest")
            key = host_key(output.get("Output") or "")
            if key:
                return str(ipaddress.IPv4Address(vm["PublicIpAddress"])), key
        if time.monotonic() >= deadline:
            raise ValueError("No ready marker from EC2. Check console output, retry doctor, or use down. "
                             "The stack may still incur charges.")
        time.sleep(5)


@contextmanager
def connection(name, region):
    ident = instance(stack(name, region))
    ip, key = endpoint(region, ident, 20)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "known_hosts")
        path.write_text(ip + " " + key + "\n")
        yield "ubuntu@" + ip, [
            "-F", "/dev/null", "-o", "GlobalKnownHostsFile=/dev/null",
            "-o", "UserKnownHostsFile=" + str(path), "-o", "HostKeyAlgorithms=ssh-ed25519",
        ]


def create(opts):
    region, label = opts.region, "kiteyard-" + opts.name
    print(f"{label} · {region or 'AWS CLI region'} · Ubuntu 24.04 · t3.small · 16 GiB encrypted gp3")
    print(f"Dedicated VPC and public IPv4 · SSH from {opts.ip}/32 · scheduled stop after 2 hours")
    print("Compute, IP, traffic and storage may cost money. Storage remains billable until down.")
    if not opts.apply:
        print("Preview only. Add --apply to create the AWS stack.")
        return
    if not opts.ip.is_global or opts.ip.is_multicast:
        raise ValueError("Specify your actual public IPv4 address.")
    parts = opts.key.expanduser().read_text().split()
    if len(parts) < 2 or parts[0] != "ssh-ed25519" or not re.fullmatch(r"[A-Za-z0-9+/]{68}", parts[1]):
        raise ValueError("Use --key with an OpenSSH Ed25519 PUBLIC key file.")
    params = [{"ParameterKey": "OperatorIp", "ParameterValue": str(opts.ip)},
              {"ParameterKey": "PublicKey", "ParameterValue": " ".join(parts[:2])}]
    print(f"Cleanup in the same account and region: ./kiteyard down {opts.name} --confirm {opts.name}"
          + (" --region " + region if region else ""), flush=True)
    created = call(region, "cloudformation", "create-stack", "--stack-name", label,
                   "--template-body", TEMPLATE.as_uri(), "--parameters", json.dumps(params),
                   "--tags", json.dumps([TAG]), "--on-failure", "DELETE")
    print("Waiting for", created["StackId"], flush=True)
    call(region, "cloudformation", "wait", "stack-create-complete", "--stack-name", created["StackId"])
    return instance(stack(opts.name, region))


def manage(opts):
    action, region = opts.action, opts.region
    if action in ("down", "sleep") and opts.confirm != opts.name:
        raise ValueError("Repeat the sandbox name after --confirm.")
    if action == "up":
        ident = create(opts)
        if not ident:
            return
    elif action == "wake" and not opts.apply:
        print("Starting this VM may incur charges. Add --apply to wake it.")
        return
    else:
        item = stack(opts.name, region)
        if action == "down":
            # Use the verified stack ARN, even if its short name is later reused.
            call(region, "cloudformation", "delete-stack", "--stack-name", item["StackId"])
            call(region, "cloudformation", "wait", "stack-delete-complete", "--stack-name", item["StackId"])
            print("Deleted", item["StackId"])
            return
        print(item["StackId"], item["StackStatus"])
        if action == "status" and not item.get("Outputs"):
            return
        ident = instance(item)
        if action == "status":
            vm = machine(region, ident)
            print(ident, vm["State"]["Name"], vm.get("PublicIpAddress", ""))
            return
        if action == "sleep":
            call(region, "ec2", "stop-instances", "--instance-ids", ident)
            call(region, "ec2", "wait", "instance-stopped", "--instance-ids", ident)
            print("Stopped. Disk charges continue until down.")
            return
        call(region, "ec2", "start-instances", "--instance-ids", ident)
        call(region, "ec2", "wait", "instance-running", "--instance-ids", ident)
    print("Waiting for the VM to announce its SSH key and runtime…", flush=True)
    ip, _ = endpoint(region, ident, 420)
    print(f"{opts.name} is ready at {ip}. Verify your SSH login with ./kiteyard doctor --aws {opts.name}"
          + (" --region " + region if region else ""))
