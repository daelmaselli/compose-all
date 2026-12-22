"""Verify terminal colors and plain redirected output."""
import io
import os
import pathlib
import runpy
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


class ColorTests(unittest.TestCase):
    """Exercise terminal detection and phase markers."""

    def setUp(self):
        """Load the command without running its entry point."""
        self.module = runpy.run_path(str(ROOT / "compose-all"), run_name="compose_test")
        self.stream = io.StringIO()
        self.stream.isatty = lambda: True

    def test_terminal_colors(self):
        """Color phase markers when the terminal supports them."""
        with mock.patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            with mock.patch("sys.stdout", self.stream):
                self.module["phase_start"]("Pull images", False)
                self.module["phase_end"]("Pull images", False)
        self.assertEqual(self.stream.getvalue(), "\x1b[36m==> Pull images\x1b[0m\n\x1b[32m<== Pull images complete\x1b[0m\n")

    def test_plain_output(self):
        """Leave redirected, unsupported and explicitly disabled output plain."""
        for env, interactive in [({"TERM": "xterm"}, False), ({"TERM": "dumb"}, True), ({}, True), ({"TERM": "xterm", "NO_COLOR": "1"}, True)]:
            with self.subTest(env=env, interactive=interactive):
                self.stream.isatty = lambda: interactive
                with mock.patch.dict(os.environ, env, clear=True):
                    self.assertEqual(self.module["colorize"]("message", "31", self.stream), "message")

    def test_stack_heading_uses_terminal_color(self):
        """Color the stack heading for ordinary Compose commands."""
        phase = self.module["phase_run"]
        context = phase.__globals__
        result = mock.Mock(returncode=0)
        with mock.patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            with mock.patch.dict(context, {"stack_dir": lambda base, stack: pathlib.Path("/tmp"), "run": mock.Mock(return_value=result)}):
                with mock.patch("sys.stdout", self.stream):
                    phase(["web"], pathlib.Path("/tmp"), ["ps"])
        self.assertEqual(self.stream.getvalue(), "\x1b[36m==> web\x1b[0m\n")


if __name__ == "__main__":
    unittest.main()
