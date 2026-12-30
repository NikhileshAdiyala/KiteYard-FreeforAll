# KiteYard-FreeforAll

**Run an agent on your own machine or cloud VM and choose exactly which project files to share with it.**

Suppose an agent needs to write tests for a pricing API. It needs the request format and a few example responses. Your pricing algorithm, production database and deployment keys can stay out of the job. KiteYard packages the files you select, runs the job in a fresh rootless Podman container and sends its output back to your terminal.

[First run](#first-run) · [See which files an agent can read](#see-which-files-an-agent-can-read) · [Bring your own agent](#bring-your-own-agent) · [Deploy to a VM](#deploy-to-a-vm) · [Real-world examples](#real-world-examples) · [Paid alternatives](#paid-alternatives) · [SOC 2](#soc-2-and-your-responsibilities)

> **Developer preview for one trusted operator.** KiteYard has no SOC 2 report. Jobs share the Linux kernel of the machine that runs them. Use reviewed images and agents with synthetic data. For hostile code, independent tenants or regulated workloads, read the [security model](SECURITY.md) and evaluate stronger isolation and operational controls first.

## Why use it?

| What you want | How KiteYard helps | What you still own |
| --- | --- | --- |
| Keep a repository private | The job gets a read-only copy of the files named in `agent.json`. Your checkout stays on your workstation. | Review every listed file, input, image layer and saved workspace for sensitive data. |
| Avoid accidental changes | The agent writes results in `/workspace` and can print a proposed patch for human review. | Review the output and decide whether to apply it. |
| Limit outbound access | The starter runs offline. Network access requires a manifest setting and a separate CLI flag. | Restrict destinations outside KiteYard if the job needs a network. |
| Repeat a job on another machine | Use the same manifest locally, on EC2, on Azure or over SSH. No KiteYard account is required. | Maintain the host, check costs and remove resources. |
| Start fresh or resume | Each job gets temporary storage unless you name a workspace. | Keep unrelated jobs in separate workspaces and back up valuable files. |

The [MIT license](LICENSE) covers the kit. You pay for any infrastructure, registry, model usage and maintenance you choose. The local examples need no model key or paid cloud account.

## First run

### 1. Get the code

Run these commands in a terminal with Git and Python 3.10 or newer. The examples use a POSIX shell.

```sh
git clone https://github.com/NikhileshAdiyala/KiteYard-FreeforAll.git
cd KiteYard-FreeforAll
python3 --version
./kiteyard --help
```

Stay in this directory for the rest of the guide. If you downloaded a ZIP and the executable bit was lost, run `chmod +x kiteyard`. The CLI uses the Python standard library. For a visual command builder, open the downloaded [quickstart.html](quickstart.html) in a browser. It works offline and only shows commands.

### 2. Choose where the job runs

| Target | Requirements |
| --- | --- |
| This computer | Linux, Python 3.10+, rootless Podman 4.9+ and cgroups v2 |
| [AWS EC2](#aws-ec2) | AWS CLI v2, OpenSSH, a cloud account and an Ed25519 SSH key |
| [Azure](#azure) | Azure CLI, OpenSSH, a subscription and an Ed25519 SSH key |
| [An existing Linux VM](#another-linux-vm) | OpenSSH and a verified non-root login to a host with the Linux runtime above |

For an Ubuntu 24.04 x86-64 target, install the runtime on that machine. Use your ordinary Linux account for the rest of the commands.

```sh
sudo apt-get update
sudo apt-get install -y python3 podman uidmap slirp4netns dbus-user-session
```

If Podman runs on a remote VM, skip the local installation and jump to [Deploy to a VM](#deploy-to-a-vm). Use the target flag on every job. Omitting it runs the job on your workstation.

### 3. Run an offline job

```sh
./kiteyard doctor
./kiteyard run examples/inbox --check
./kiteyard run examples/inbox < examples/inbox/tickets.json
```

`doctor` checks the target's Podman version, rootless mode and cgroups. `--check` validates the bundle locally and prints the manifest without starting a job. The first real run may need Internet access **on the host** to pull the pinned Python image. The job itself runs offline.

The [inbox example](examples/inbox) applies routing rules to three fictional support tickets. Expect these assignments.

```json
[
  {"id": "A41", "queue": "on-call"},
  {"id": "A42", "queue": "billing"},
  {"id": "A43", "queue": "general"}
]
```

### 4. Try persistence and cleanup

Use a new workspace name for this exercise. The example remembers processed ticket IDs in `/workspace/seen.json`.

```sh
./kiteyard run examples/inbox --workspace inbox-tutorial < examples/inbox/tickets.json
./kiteyard run examples/inbox --workspace inbox-tutorial < examples/inbox/tickets.json
./kiteyard workspaces
```

The first run returns the three assignments. The second returns `[]` because it sees the saved IDs. Without `--workspace`, each run starts fresh. To permanently remove just the tutorial data, run the following command.

```sh
./kiteyard forget inbox-tutorial --confirm inbox-tutorial
```

## See which files an agent can read

**Read-only means readable.** To keep code confidential from a job, leave it out of the bundle, container image, task input and any attached storage. Also deny network paths and credentials that would let the job fetch it.

The [scope example](examples/scope) contains a fictional implementation, `internal.py`, next to an API contract. Check what is on disk, inspect the file list and run the probe.

```sh
ls examples/scope
./kiteyard run examples/scope --check
./kiteyard run examples/scope
```

The manifest lists only `check.py` and `contract.json`. Expect this result inside the container.

```json
{
  "operation": "quote",
  "visible_files": ["check.py", "contract.json"],
  "implementation_visible": false,
  "contract_writable": false
}
```

Try the opposite with a disposable copy of the fictional example. Add `"internal.py"` to its `files` array and rerun that copy. The implementation becomes visible while the contract remains read-only. The probe checks the contents of `/agent`. It cannot establish that the code is absent from every other possible source.

### What each part of the job can see

```text
Workstation                          Linux execution host
agent.json → validate file list ──→  rootless Podman container
task input → stdin             ──→    /agent         selected files, read-only
explicit secrets               ──→    /run/secrets   supplied values, readable
                                      /workspace     temporary or named storage
terminal or result file        ←──   stdout, stderr and exit status
```

For remote jobs, the CLI sends the runner and payload over SSH. The target operator can read the payload. The job can read the image contents and any supplied secrets. It can print what it reads, including when offline. Review output before storing it in logs or passing it to another tool.

**A practical code-review workflow**

1. Create a small, separate folder containing the review program, a public contract and redacted fixtures. If the task needs code, include only the relevant module or a reviewed diff.
2. Keep `.git`, production configuration, private repositories and deploy credentials out of the image and payload. Inspect the image build context as well as the manifest.
3. Run `--check`, review the file list and use a fresh workspace. Keep networking off whenever possible.
4. Let the agent return findings or a proposed patch on stdout. Review it outside the sandbox. Use your trusted CI system for tests and a human approval step for merging or deployment.

If the agent only needs the **result** of private business logic, a trusted process can compute it beforehand and pass sanitized output on stdin. For live access, put a narrow, authenticated service in front of that logic and enforce egress restrictions separately. A prompt telling the model to ignore a file cannot prevent a process from reading it.

## Bring your own agent

### 1. Create a starter and change the code

```sh
./kiteyard init my-agent
printf 'Inspect the queue\n' | ./kiteyard run my-agent
```

The starter prints `Run 1 · Inspect the queue`. Replace `my-agent/agent.py` with your program. It can read a task from stdin, write temporary files under `/workspace` and return a result on stdout. Edit `agent.json` when the files or executable change. Each run ships the current bundle.

### 2. Define the runtime

For an existing project, place `agent.json` beside its files. This JavaScript example assumes you already have `main.js` and `instructions.txt` in that folder.

```json
{
  "image": "docker.io/library/node:22-alpine",
  "command": ["node", "/agent/main.js"],
  "files": ["main.js", "instructions.txt"],
  "network": false,
  "timeout": 90
}
```

| Field | What to set |
| --- | --- |
| `image` | A fully qualified OCI image with an explicit tag or SHA-256 digest. Prefer a reviewed digest. Cached tags may be stale. Install dependencies in the image and authenticate private registries on the target. |
| `command` | An executable followed by its arguments. This overrides the image entrypoint. Use absolute paths under `/agent` for uploaded files. A packaged agent can run an executable in the image with `"files": []`. |
| `files` | Up to 128 regular relative filenames, 4 MiB combined. Directories, links, hidden paths, `.pem` and `.key` files are refused. Ordinary files can still contain credentials. |
| `network` | A boolean. `true` requires the caller to add `--allow-network`. This grants broad outbound access. |
| `timeout` | An integer from 1 to 1800 seconds. VM creation and image pulls happen outside this timer. |

Each job runs as UID 1000 with a read-only root filesystem, dropped capabilities, no new privileges, one CPU, 512 MiB of RAM and up to 64 processes. Temporary `/workspace` and `/tmp` each have a 64 MiB limit. A named workspace uses the host disk and has no KiteYard disk quota.

### 3. Supply input and collect results

```sh
./kiteyard run my-agent --check
printf 'Review yesterday’s batch\n' | ./kiteyard run my-agent > result.txt
cat result.txt
```

Input is limited to 4 MiB. The CLI relays stderr and the exit status separately from stdout. Job output has no size cap. A named workspace belongs to a host and Linux account. Any job using its name can read previous files. Only one job can use that workspace at once.

### 4. Connect a model when needed

The optional [reviewer](examples/reviewer) sends a draft to a chat completions endpoint. Review its code and the destination before using it. The provider receives your draft and may charge for it.

1. Use a secret manager to set `MODEL_URL` to the full HTTPS chat completions URL, `MODEL_ID` to a supported model and `MODEL_KEY` to a scoped token in your shell environment.
2. Prepare a synthetic draft and check the manifest.
3. Grant access to the three named values for this run.

```sh
printf 'Our pilot processes three sample tickets.\n' > draft.txt
./kiteyard run examples/reviewer --check
./kiteyard run examples/reviewer --allow-network \
  --secret MODEL_URL --secret MODEL_ID --secret MODEL_KEY < draft.txt
```

The program reads those values from `/run/secrets/NAME`. A mounted secret is available to the agent. For credentials that must stay hidden, use an external proxy that authenticates approved requests on the agent's behalf. KiteYard does not ship that proxy.

## Deploy to a VM

Each cloud VM hosts the runner. Each invocation starts a new **container on that VM**. Multiple jobs on one VM share its kernel. For different trust boundaries, use different hosts, accounts and networks. The cloud helpers are experimental. Their command paths have been tested with simulated provider responses. A live cloud deployment has yet to be verified.

Use short-lived cloud credentials. Keep your private SSH key on your workstation and use an SSH agent for encrypted keys. Both helpers default to `~/.ssh/id_ed25519.pub`. If you use another key, pass `--key PATH.pub` at creation and `--identity PATH` to remote runner commands.

### AWS EC2

**1. Check the account and preview.** Install AWS CLI v2 and OpenSSH. Choose a region and confirm your identity. The example address can be used for a preview only.

```sh
export AWS_REGION=ap-south-1
aws sts get-caller-identity
./kiteyard up lab --ip 203.0.113.7
```

Review the [CloudFormation template](infra/aws.yaml). The operator needs stack management, permission to create and remove the listed EC2 and VPC resources, read access to Canonical's public AMI parameter, and EC2 describe, console output, start and stop permissions. The preview itself makes no AWS calls.

**2. Create the VM only after reviewing costs.** Enter your workstation's actual public IPv4 address without a CIDR suffix. The `--apply` command starts billable resources.

```sh
printf 'Your public IPv4 address: '
read -r OPERATOR_IP
./kiteyard up lab --ip "$OPERATOR_IP" --apply
```

The stack creates an Ubuntu 24.04 t3.small instance, an encrypted 16 GiB gp3 root disk, a dedicated VPC, a public subnet, an internet gateway and a public IPv4 address. SSH ingress is limited to the supplied IPv4 address. The instance has no IAM role. The CLI gets the host key from EC2 console output and checks it during SSH login.

**3. Verify the VM, then run the same job remotely.**

```sh
./kiteyard status lab
./kiteyard doctor --aws lab
./kiteyard run examples/scope --aws lab
./kiteyard run examples/inbox --aws lab --workspace inbox < examples/inbox/tickets.json
./kiteyard workspaces --aws lab
```

**4. Pause and resume if needed.** Sleep ends processes and keeps the disk. Wake can change the public IP and resumes compute billing.

```sh
./kiteyard sleep lab --confirm lab
./kiteyard wake lab --apply
./kiteyard doctor --aws lab
```

**5. Export results and remove the stack.** The guest schedules a stop two hours after boot. It can fail, and starting a job does not reset it. Disk charges continue while stopped. Running compute, IPv4, storage and traffic can cost money. The command below permanently deletes the VM and its files.

```sh
./kiteyard down lab --confirm lab
```

Verify deletion of `kiteyard-lab` in CloudFormation in the same region and account, even after a failed or interrupted deployment. Check for retained resources. The guest timer is never a spending cap.

### Azure

**1. Check the subscription and preview** with Azure CLI and OpenSSH. Review the [helper](infra/azure.py) and choose a region with the requested VM size.

```sh
az account show
python3 infra/azure.py lab --location centralindia --ip 203.0.113.7
```

**2. Create a billable VM** only when ready. This helper creates a dedicated resource group, Ubuntu VM, public IP and network security group with a rule for SSH from your IP. **There is no automatic stop on this path.**

```sh
printf 'Your public IPv4 address: '
read -r OPERATOR_IP
python3 infra/azure.py lab --location centralindia --ip "$OPERATOR_IP" --apply
```

**3. Verify the SSH fingerprint** through the Azure console before accepting it on first login. Enter the VM address printed by the helper.

```sh
printf 'VM public IP: '
read -r VM_IP
ssh "operator@$VM_IP" 'cloud-init status --wait'
./kiteyard doctor --ssh "operator@$VM_IP"
./kiteyard run examples/scope --ssh "operator@$VM_IP"
```

**4. Inspect the resource group** after use or partial failure.

```sh
az resource list -g kiteyard-lab -o table
```

Only if every resource in that group belongs to this disposable sandbox, run `az group delete -n kiteyard-lab`. This deletes the entire group. Verify removal in Azure.

### Another Linux VM

1. Create a dedicated Ubuntu 24.04 VM through your provider. Set an SSH public key, limit inbound SSH to a private network or your IP and supply [cloud-init.yaml](infra/cloud-init.yaml) as user data. For an existing VM, install the packages in [First run](#first-run).
2. Verify the SSH fingerprint in your provider console before the first login. Use a non-root account. Replace `ubuntu@HOST` below with your login or SSH config alias. Skip the cloud-init wait if your existing machine does not use cloud-init.
3. Check the runtime, then run a reviewed job. Add the same `--ssh` flag to `workspaces` and `forget` when managing remote data.

```sh
ssh ubuntu@HOST 'cloud-init status --wait'
./kiteyard doctor --ssh ubuntu@HOST
./kiteyard run examples/scope --ssh ubuntu@HOST
./kiteyard run examples/inbox --ssh ubuntu@HOST < examples/inbox/tickets.json
```

4. Stop or destroy the VM, disks and reserved addresses through the provider. Set your own budget alerts and shutdown policy. The built-in lifecycle commands manage only the AWS stacks created by KiteYard.

## Real-world examples

These teams have publicly described their own systems. The last column suggests a smaller exercise for KiteYard users. **No adoption of KiteYard or endorsement is implied.** Locations identify the organizations, not where customer data is processed.

| Team and source | How they limit risk | What you can try with KiteYard |
| --- | --- | --- |
| [Sakana AI, Japan](https://e2b.dev/customers/sakana-ai) · E2B customer story | Sakana Chat runs generated code on a user's files in a microVM assigned to a conversation, away from the chat application. | Run a reviewed report generator with one synthetic spreadsheet and a fresh workspace. Use a dedicated VM when the kernel boundary matters. Separate workspace names alone cannot isolate mutually untrusted users. |
| [Grab, Singapore](https://engineering.grab.com/part-2-palana-architecture) · Palana engineering report | Grab gives each agent its own environment. Proxies restrict destinations and can attach credentials without exposing the real token to the agent. | Start offline and pass a prepared response on stdin. If a live API is necessary, enforce routing through your own proxy. The built-in `--secret` option exposes the value to the job. |
| [Stripe, Ireland and the US](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2) · Minions engineering report | Stripe gives coding agents working copies of code in QA environments while withholding production services, live customer data and arbitrary outbound network access. | Share a reviewed diff and test fixtures with an offline checker. Keep the deploy key and merge decision outside the job. |
| [Spotify, Sweden](https://engineering.atspotify.com/2026/06/code-with-claude-coding-is-no-longer-the-constraint) · Honk engineering report | Spotify schedules coding sessions in Kubernetes pods and uses fleet tooling to choose migration targets and track pull requests. | Rehearse one migration against a disposable module. Have the job emit a patch, then run [independent validation](https://www.engineering.atspotify.com/2025/12/feedback-loops-background-coding-agents-part-3) in CI. You supply the scheduling and review system. |

The distinction that matters for a coding agent is **which code the task actually needs**. An agent reviewing one diff can work from a small bundle. A migration agent may need a full checkout. If you supply that checkout, assume the agent can read all of it and isolate production data, credentials and deployment permissions separately.

## Paid alternatives

Provider documentation reviewed on 30 December 2026. Follow the linked pricing and security pages for current terms. The capabilities below can depend on the plan and deployment model. The SOC column summarizes provider statements. We have not examined their private audit reports.

| Option | Isolation and operational controls | What you pay for | SOC 2 evidence |
| --- | --- | --- | --- |
| **KiteYard-FreeforAll** | Rootless containers on a host you operate. Selected read-only files, temporary or named storage, offline or broadly networked jobs. | No kit license fee. You cover VM uptime, disks, networking, models, patching, monitoring and support. | **No SOC 2 report** |
| [Agent37](https://www.agent37.com/) | Standard sandboxes use gVisor. Full VMs have a separate kernel. The service manages persistent disks and sleep/wake. | [Metered compute and retained disk](https://www.agent37.com/docs/faq). Stopping compute leaves storage charges. | [Agent37 lists a Type II report on request](https://www.agent37.com/docs/faq) |
| [E2B](https://e2b.dev/security) | A Firecracker microVM per sandbox, with managed templates and lifecycle operations. Useful when a separate kernel for each session is important. | [Running sandbox usage by the second, with paid plans for additional capacity](https://e2b.dev/pricing). | [Type II report under NDA](https://trust.e2b.dev/) |
| [Daytona](https://www.daytona.io/) | Managed VMs, [organization audit logs](https://www.daytona.io/docs/en/audit-logs/) and [outbound domain or network rules](https://www.daytona.io/docs/en/network-limits/) on eligible tiers. | [Compute by the second and persistent storage](https://www.daytona.com/pricing), with enterprise options. | [Trust Center lists Type I and Type II reports](https://trust.daytona.io/) |
| [Modal Sandboxes](https://modal.com/docs/guide/security) | Managed isolation using gVisor or microVMs. [Outbound policies](https://modal.com/docs/guide/sandbox-networking) can restrict destinations and inject credentials for specific HTTPS domains. | [Active CPU and memory usage](https://modal.com/pricing) plus applicable plan and resource charges. | [Type II report available from Modal](https://modal.com/docs/guide/security) |

**Compare one actual workload.** For 100 one-minute jobs in a day, the jobs occupy 100 minutes of runtime. A dedicated VM left running for the day bills for 24 hours of uptime even when idle. A managed provider may bill by active resources, retained storage and plan minimums. Include startup time, concurrency, traffic, model costs and the engineering time spent maintaining the host before comparing totals.

**Choose self-hosting** when one operator wants to inspect the runner, control the machine and run reviewed jobs with narrow inputs. **Evaluate a managed service** when you need high concurrency, separate kernels per session, centralized identity, network policies, audit evidence or an accountable support team. Verify the exact features and terms for your plan.

## SOC 2 and your responsibilities

**KiteYard has no SOC 2 Type I or Type II report.** This project distributes source code. It offers no independently examined hosted service, managed incident response, central audit trail or contractual uptime guarantee.

[AICPA's SOC 2 guidance](https://www.aicpa-cima.com/cpe-learning/publication/soc-2-reporting-on-an-examination-of-controls-at-a-service-organization-relevant-to-security-availability-processing-integrity-confidentiality-or-privacy) describes an examination of controls over a defined service organization's system. Type I assesses the design of controls at a point in time. Type II also tests their operating effectiveness over a specified period. A report covers the system, criteria and period named in it. It cannot guarantee that an agent will behave safely or that a particular configuration protects your source.

For example, a vendor can show an auditor who approved operator access, how production changes were reviewed and how incidents were handled. A sandbox can restrict a process without producing any of that organizational evidence. Running KiteYard on a cloud provider with a SOC report does not transfer that report to your deployment.

Before using sensitive workloads, ask these questions.

- **Scope** — Does the current report cover the exact sandbox service, region, hosting model and controls you need? Request the report, check exceptions, review customer responsibilities and ask about gaps since the audit period.
- **Access** — Who can read uploaded code, logs, snapshots, credentials and backups? Who revokes access and reviews permissions?
- **Containment** — Which kernel does the job share? Which network destinations and tools are reachable? Can the agent read a raw credential or only request a specific action?
- **Operations** — Who patches the host, records changes, monitors incidents, restores backups and proves that files were deleted?

For a self-hosted installation, assign those responsibilities to named people and retain evidence in your own systems. If procurement requires a vendor SOC 2 report, this project cannot provide one.

## Troubleshooting

| Symptom | Next check |
| --- | --- |
| `doctor` fails | Run `podman info` as the ordinary login user on the target. Confirm rootless mode, cgroups v2, Podman 4.9+ and subordinate UID/GID ranges in `/etc/subuid` and `/etc/subgid`. |
| The image cannot be pulled | Check host connectivity, architecture and registry access. The agent's network flag does not control image pulls. |
| A file is missing | Check `files` and the paths printed by `--check`. Read uploaded files under `/agent` and write output under `/workspace`. |
| Repeated jobs return old data | Check the target and workspace name. Run without `--workspace` to start fresh. |
| SSH refuses a connection | Verify the non-root login, key, source IP and host fingerprint. For EC2, check the ready marker and stack events. Keep host verification enabled. |
| A cloud command failed | Check the provider's inventory immediately. A timeout can leave resources running. Export required files and verify cleanup. |

## Development and license

Run `python3 -B -m unittest discover -s tests -v` for offline checks. Run `python3 -B tests/smoke.py` for the local Podman suite. See [Contributing](CONTRIBUTING.md), [Security](SECURITY.md) and the [MIT license](LICENSE). Third-party images, dependencies and model services have their own terms.

Implementation references include [Podman run](https://docs.podman.io/en/v4.9.3/markdown/podman-run.1.html), [EC2 instance properties](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ec2-instance.html), [Canonical Ubuntu AMIs](https://ubuntu.com/aws/docs/aws-how-to/instances/find-ubuntu-images/), [Azure VM creation](https://learn.microsoft.com/en-us/cli/azure/vm#az-vm-create) and [cloud-init](https://docs.cloud-init.io/en/latest/reference/modules.html).
