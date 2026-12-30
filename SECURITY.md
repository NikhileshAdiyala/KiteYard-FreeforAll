# Security model

KiteYard is a single-operator developer preview. Run only workloads and images you have reviewed. Treat every user of the same Linux account as trusted. For separate trust boundaries, use separate VMs, accounts and networks.

- Cloud provisioning creates a VM for the operator. Each run starts a rootless container sharing that VM's kernel. Local runs share the local Linux kernel. There is no per-job hypervisor boundary or hosted multi-tenant isolation.
- Use a dedicated machine without production data, instance roles or other ambient credentials. Keep the provider's metadata service and internal networks inaccessible to workloads. The AWS template requires IMDSv2 and a one-hop response limit. These settings alone cannot protect metadata from every network configuration.
- The container runs as UID 1000, drops capabilities, sets no-new-privileges, uses a read-only root and has CPU, memory, process and runtime limits. Review image provenance and pin digests. The host can contact image registries even for jobs with networking off.
- Outbound networking is a broad permission. A networked agent may reach other services visible from the host, including private addresses. Enforce destination restrictions with your cloud network policy or an egress proxy. Never expose the original demo server or a Podman socket to the Internet.
- The CLI transfers listed files and named secrets over SSH. The target host and agent can read them. Secret files use a temporary directory under /dev/shm. An interrupted runner may leave temporary data. Agents can print, persist or forward anything they receive. Use disposable credentials, verify endpoints and rotate any exposed token.
- Named workspaces persist on the host disk. Anyone with access to that account can read them. Restrict file access, budget disk space and back up required data outside the VM before teardown. Output size and persistent disk usage have no application quota.
- Jobs are synchronous. A lost connection can leave a job running until timeout. Verify results before retrying actions with side effects. There is no built-in queue, automatic retry, metered billing or guarantee of exactly-once execution.
- Treat cloud previews as descriptions of intended resources. Check provider limits, pricing, IAM, logs, instance state and deletion. Never rely on a guest shutdown timer as your only cost control.

If you find a security issue, report it privately to the project maintainer. Include a minimal reproduction with fabricated data and omit credentials, customer files and private infrastructure details.
