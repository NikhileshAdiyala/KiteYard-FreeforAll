import base64
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from runtime import aws, cli, worker
from infra import azure

KEY = "ssh-ed25519 " + "A" * 68


def parse(*args):
    return cli.parser().parse_args(args)


class Bundle(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "job"
        with contextlib.redirect_stdout(io.StringIO()):
            cli.init(self.path)
        self.spec = json.loads((self.path / "agent.json").read_text())

    def load(self, **changes):
        (self.path / "agent.json").write_text(json.dumps({**self.spec, **changes}))
        return cli.bundle(self.path, False, [])

    def test_explicit_files_only(self):
        (self.path / ".env").write_text("private")
        (self.path / "unrelated.txt").write_text("private")
        req = self.load()
        self.assertEqual(list(req["files"]), ["agent.py"])
        self.assertNotIn("private", json.dumps(req))
        self.assertEqual(self.load(files=[])["files"], {})

    def test_refuse_links_and_sensitive_files(self):
        (self.path / "link").symlink_to("agent.py")
        (self.path / "real").write_text("data")
        os.link(self.path / "real", self.path / "hard")
        for filename in [".env", "keys.pem", "../anything", "link", "hard", "/etc/passwd", "a/../b"]:
            with self.subTest(filename), self.assertRaises(ValueError):
                self.load(files=[filename])

    def test_manifest_validation(self):
        for change in [dict(command="echo anything"), dict(image="alpine"), dict(network="false"),
                       dict(network=True), dict(timeout=True), dict(timeout=1801), dict(timeout=0),
                       dict(files=["agent.py"] * 2), dict(typo=True), dict(image="--privileged")]:
            with self.subTest(change), self.assertRaises(ValueError):
                self.load(**change)

    def test_size(self):
        (self.path / "big").write_bytes(b"x" * cli.MAX_BYTES)
        with self.assertRaises(ValueError):
            self.load(files=["big", "agent.py"])

    def test_credentials_and_ssh(self):
        with patch.dict(os.environ, {"DEMO_KEY": "sentinel-value"}):
            req = cli.bundle(self.path, False, ["DEMO_KEY"])
            opts = parse("run", str(self.path), "--ssh", "user@node")
            with patch("runtime.cli.subprocess.run") as run:
                cli.dispatch(opts, req)
                args, kw = run.call_args
                self.assertIn("StrictHostKeyChecking=yes", args[0])
                self.assertIn("ForwardAgent=no", args[0])
                self.assertNotIn("sentinel-value", str(args))
                self.assertNotIn("DEMO_KEY", kw["env"])
                self.assertIn(b"sentinel-value", kw["input"])
        for value in ["-oProxyCommand=bad", "a;exit", "user@-bad", "x y"]:
            with self.assertRaises(ValueError):
                cli.ssh_command(value, [], 100)

    def test_argv_and_limits(self):
        spec = self.load(command=["node", "/agent/run.js", "x ; $HOME"])["manifest"]
        cmd = worker.command(spec, "/dir", None, None)
        self.assertEqual(cmd[-1], "x ; $HOME")
        for flag in ["--network=none", "--memory=512m", "--pids-limit=64", "--cpus=1",
                     "--cap-drop=all", "--read-only", "--timeout=60", "--http-proxy=false"]:
            self.assertIn(flag, cmd)
        self.assertNotIn("--privileged", cmd)
        spec["network"] = True
        self.assertIn("--network=private", worker.command(spec, "/dir", None, None))

    def test_guard_unrelated_volume(self):
        with patch("runtime.worker.pod", return_value='[{"Labels":{}}]'):
            with self.assertRaises(ValueError):
                worker.workspace("other", False)


class Cloud(unittest.TestCase):
    def setUp(self):
        self.item = {"StackName": "kiteyard-lab", "StackStatus": "CREATE_COMPLETE",
                     "StackId": "arn:example", "Tags": [aws.TAG],
                     "Outputs": [{"OutputKey": "InstanceId", "OutputValue": "i-12345678"}]}

    def test_offline_previews(self):
        with patch("runtime.aws.call") as client, contextlib.redirect_stdout(io.StringIO()):
            aws.manage(parse("up", "lab", "--ip", "203.0.113.7"))
            aws.manage(parse("wake", "lab"))
            client.assert_not_called()

    def test_only_our_stack(self):
        with patch("runtime.aws.call", return_value={"Stacks": [{**self.item, "Tags": []}]}) as client:
            with self.assertRaises(ValueError):
                aws.manage(parse("down", "lab", "--confirm", "wrong"))
            client.assert_not_called()
            with self.assertRaises(ValueError):
                aws.manage(parse("down", "lab", "--confirm", "lab"))
            self.assertEqual(client.call_count, 1)

    def test_aws_provision(self):
        vm = {"State": {"Name": "running"}, "PublicIpAddress": "198.51.100.13"}
        responses = [{"StackId": "arn:example"}, {}, {"Stacks": [self.item]},
                     {"Reservations": [{"Instances": [vm]}]}, {"Output": "KITEYARD-READY " + KEY}]
        with tempfile.TemporaryDirectory() as folder, patch("runtime.aws.call", side_effect=responses) as client:
            public = Path(folder, "demo.pub")
            public.write_text(KEY + " private-comment")
            with contextlib.redirect_stdout(io.StringIO()):
                aws.manage(parse("up", "lab", "--ip", "1.1.1.1", "--region", "ap-south-1",
                                 "--key", str(public), "--apply"))
            self.assertNotIn("private-comment", str(client.call_args_list))
            self.assertIn("create-stack", client.call_args_list[0].args)
            self.assertIn("stack-create-complete", client.call_args_list[1].args)
            self.assertIn("get-console-output", client.call_args_list[-1].args)
            self.assertTrue(all(call.args[0] == "ap-south-1" for call in client.call_args_list))

    def test_lifecycle(self):
        for action, flag, expected in [
            ("sleep", ["--confirm", "lab"], "stop-instances"),
            ("wake", ["--apply"], "start-instances"),
            ("down", ["--confirm", "lab"], "delete-stack"),
        ]:
            with patch("runtime.aws.call", return_value={"Stacks": [self.item]}) as client, \
                    patch("runtime.aws.endpoint", return_value=("192.0.2.15", KEY)), \
                    contextlib.redirect_stdout(io.StringIO()):
                aws.manage(parse(action, "lab", *flag))
                self.assertIn(expected, client.call_args_list[1].args)
                if action == "down":
                    self.assertIn(self.item["StackId"], client.call_args_list[1].args)

    def test_ssh_identity(self):
        data = f"other console lines\nKITEYARD-READY {KEY} vm\n"
        self.assertEqual(aws.host_key(data), KEY)
        self.assertEqual(aws.host_key(base64.b64encode(data.encode()).decode()), KEY)
        self.assertIsNone(aws.host_key("KITEYARD-READY ssh-ed25519 broken"))
        with patch("runtime.aws.stack", return_value=self.item), \
                patch("runtime.aws.endpoint", return_value=("192.0.2.5", KEY)):
            with aws.connection("lab", None) as (target, flags):
                self.assertEqual(target, "ubuntu@192.0.2.5")
                path = Path(next(x.split("=", 1)[1] for x in flags if x.startswith("UserKnownHostsFile=")))
                self.assertEqual(path.read_text(), "192.0.2.5 " + KEY + "\n")
            self.assertFalse(path.exists())

    def test_azure_plan(self):
        steps = azure.plan("kiteyard-test", "centralindia", "203.0.113.7", "/demo.pub")
        self.assertIn("203.0.113.7/32", steps[2])
        self.assertEqual(steps[3][steps[3].index("--nsg-rule") + 1], "NONE")
        self.assertIn("--custom-data", steps[3])
        with patch.object(sys, "argv", ["azure.py", "lab", "--ip", "203.0.113.1",
                                        "--location", "centralindia"]), \
                patch.object(subprocess, "Popen") as popen, contextlib.redirect_stdout(io.StringIO()):
            azure.main()
            popen.assert_not_called()

    def test_azure_refuses_existing_group_and_provisions_new_group(self):
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder, "operator.pub")
            key.write_text(KEY + " test")
            args = ["azure.py", "lab", "--ip", "1.1.1.1", "--location", "centralindia",
                    "--key", str(key), "--apply"]
            with patch.object(sys, "argv", args), contextlib.redirect_stdout(io.StringIO()), \
                    patch.object(subprocess, "check_output", side_effect=["true", "false", "192.0.2.1"]) as query, \
                    patch.object(subprocess, "run") as run:
                with self.assertRaises(SystemExit):
                    azure.main()
                run.assert_not_called()
                azure.main()
                self.assertEqual(run.call_count, 3)
                self.assertEqual(query.call_args.args[0][:3], ["az", "vm", "create"])

    def test_reviewer_uses_configured_endpoint(self):
        from examples.reviewer import review
        settings = {"MODEL_URL": "https://model.example/v1/chat/completions",
                    "MODEL_ID": "demo", "MODEL_KEY": "dummy"}
        with patch.object(review, "setting", side_effect=settings.__getitem__), \
                patch.object(review, "HTTPSConnection") as https, \
                patch.object(sys, "stdin", io.StringIO("draft")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"choices":[{"message":{"content":"review"}}]}'
            review.main()
            self.assertEqual(out.getvalue(), "review\n")
            self.assertEqual(https.call_args.args[0], "model.example")
            args = https.return_value.request.call_args.args
            self.assertEqual(args[:2], ("POST", "/v1/chat/completions"))
            self.assertEqual(json.loads(args[2])["messages"][-1]["content"], "draft")
            self.assertEqual(args[3]["Authorization"], "Bearer dummy")
