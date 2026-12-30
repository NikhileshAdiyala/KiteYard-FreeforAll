# Contributing

Keep the agent contract portable across providers. A job should run through the same manifest and standard streams locally and remotely. Add a regression test with each bug fix. Use synthetic inputs and keep cloud tests opt-in.

## Checks

Run from the kit root with Python 3.10 or newer.

```sh
python3 -B -m unittest discover -s tests -v
./kiteyard run examples/inbox --check
./kiteyard up lab --region ap-south-1 --ip 203.0.113.7
python3 infra/azure.py lab --location centralindia --ip 203.0.113.7
```

These checks need no cloud credentials. With cfn-lint installed, validate the AWS template using `cfn-lint --regions ap-south-1 us-east-1 --template infra/aws.yaml`.

For the live local integration test, use a non-root Linux login with Podman, user cgroups and rootless networking. Run `python3 -B tests/smoke.py`. It may pull the pinned Python image. It creates temporary containers and a randomly named volume, tests isolated and persistent runs, secret injection, network selection and timeout, then removes the test volume.

## Where changes go

- `runtime/cli.py` validates a bundle and selects the target.
- `runtime/worker.py` is streamed to the VM. Keep it self-contained and standard-library only.
- `runtime/aws.py` manages tagged CloudFormation stacks. `infra/` contains the cloud templates and Azure CLI helper.
- `quickstart.html`, `quickstart.css` and `quickstart.js` form a static command builder. Keep credentials and execution out of the browser.

Before declaring a cloud provider tested, launch in a disposable account, verify login and resource limits, run a user-defined job, check persistence, tear down and confirm the provider inventory. Do not publish private IPs, account numbers or keys with the results.
