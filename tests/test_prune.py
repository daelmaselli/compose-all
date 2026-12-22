"""Verify standalone and update cleanup without touching Docker resources."""
import contextlib
import io
import pathlib
import runpy
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PruneTests(unittest.TestCase):
    """Exercise the shared prune commands and standalone dispatch."""

    def setUp(self):
        """Load the command without running its entry point."""
        self.module = runpy.run_path(str(ROOT / "compose-all"), run_name="compose_test")
        self.context = self.module["main"].__globals__

    def test_commands_and_log(self):
        """Run the same four commands in order and retain update output."""
        result = subprocess.CompletedProcess([], 0, stdout="done\n", stderr="")
        with tempfile.TemporaryDirectory() as temp:
            logfile = pathlib.Path(temp) / "cleanup.log"
            with mock.patch.object(subprocess, "run", return_value=result) as run:
                self.module["prune_resources"](logfile=logfile, quiet=True)
            self.assertEqual(logfile.read_text(), "done\n" * 4)
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            ["docker", "container", "prune", "-f", "--filter", "label!=com.docker.compose.project"],
            ["docker", "network", "prune", "-f"],
            ["docker", "image", "prune", "-af"],
            ["docker", "builder", "prune", "-af"],
        ])

    def test_failure_stops_remaining_commands(self):
        """Stop immediately when a Docker prune command fails."""
        result = subprocess.CompletedProcess([], 1, stdout="", stderr="failure")
        with mock.patch.object(subprocess, "run", return_value=result) as run:
            with self.assertRaisesRegex(self.module["ComposeError"], "failure"):
                self.module["prune_resources"](quiet=True)
        self.assertEqual(run.call_count, 1)

    def test_dispatch_without_configuration(self):
        """Dispatch prune without loading stack configuration."""
        with mock.patch.dict(self.context, {
            "read_config": mock.Mock(side_effect=AssertionError("unexpected config read")),
            "prune_resources": mock.Mock(),
        }):
            self.assertEqual(self.module["main"](["prune"]), 0)
            self.context["prune_resources"].assert_called_once_with()

    def test_reject_stack_options_and_extra_arguments(self):
        """Reject stack selectors and unsupported prune arguments."""
        for args in (["-l", "TEST", "prune"], ["-p", "prune"], ["-r", "prune"]):
            with self.subTest(args=args), self.assertRaises(self.module["ComposeError"]):
                self.module["main"](args)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.module["main"](["prune", "extra"])


if __name__ == "__main__":
    unittest.main()
