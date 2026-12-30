#!/usr/bin/env python3
"""Preview or provision an Ubuntu VM with Azure CLI. Use KiteYard's SSH target."""
import argparse
import ipaddress
from pathlib import Path
import re
import shlex
import subprocess
import sys


def plan(group, location, ip, key):
    common = ["--resource-group", group]
    return [
        ["az", "group", "create", "--name", group, "--location", location, "--tags", "KiteYardKit=vm-v1"],
        ["az", "network", "nsg", "create", *common, "--name", "operator"],
        ["az", "network", "nsg", "rule", "create", *common, "--nsg-name", "operator",
         "--name", "owner-ssh", "--priority", "100", "--direction", "Inbound", "--access", "Allow",
         "--protocol", "Tcp", "--source-address-prefixes", f"{ip}/32", "--destination-port-ranges", "22"],
        ["az", "vm", "create", *common, "--name", "sandbox", "--image", "Canonical:ubuntu-24_04-lts:server:latest",
         "--size", "Standard_B2s", "--admin-username", "operator", "--authentication-type", "ssh",
         "--ssh-key-values", str(key), "--nsg", "operator", "--nsg-rule", "NONE",
         "--public-ip-sku", "Standard", "--custom-data", str(Path(__file__).with_name("cloud-init.yaml")),
         "--query", "publicIpAddress", "--output", "tsv"],
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--location", required=True)
    parser.add_argument("--ip", type=ipaddress.IPv4Address, required=True)
    parser.add_argument("--key", type=Path, default=Path("~/.ssh/id_ed25519.pub"))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch("[a-z][a-z0-9-]{0,39}", args.name) or not re.fullmatch("[a-z][a-z0-9]+", args.location):
        parser.error("Use a lowercase sandbox name and Azure location code.")
    group = "kiteyard-" + args.name
    key = args.key.expanduser().resolve()
    steps = plan(group, args.location, args.ip, key)
    print("Azure resources incur charges until removed. This VM has no automatic stop.")
    print(f"Inspect with az resource list -g {group} -o table before cleanup with az group delete -n {group}", flush=True)
    if not args.apply:
        print("Preview only. Add --apply to provision.")
        for step in steps:
            print(shlex.join(step))
        return
    if not args.ip.is_global or args.ip.is_multicast:
        parser.error("Use your public IPv4 address.")
    if not re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/]{68}(?: [^\n]*)?", key.read_text().strip()):
        parser.error("Use an Ed25519 SSH public key.")
    exists = subprocess.check_output(["az", "group", "exists", "--name", group, "-o", "tsv"], text=True)
    if exists.strip().lower() != "false":
        sys.exit("Refusing to reuse an existing resource group.")
    for step in steps[:-1]:
        subprocess.run(step + ["--output", "none"], check=True)
    host = ipaddress.IPv4Address(subprocess.check_output(steps[-1], text=True).strip())
    print("Check the host fingerprint in Azure before accepting it via SSH.")
    print(f"ssh operator@{host} 'cloud-init status --wait'")
    print(f"./kiteyard doctor --ssh operator@{host}")


if __name__ == "__main__":
    main()
