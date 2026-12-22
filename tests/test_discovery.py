"""Verify discovery of existing Compose projects without a Docker daemon."""
import json
import pathlib
import runpy
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


class DiscoveryTests(unittest.TestCase):
    """Exercise project discovery and recorded Compose options."""

    def setUp(self):
        """Prepare isolated working directories and Compose metadata."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.module = runpy.run_path(str(ROOT / "compose-all"), run_name="compose_test")
        self.context = self.module["discover_stacks"].__globals__
        self.directory = self.root / "stack"
        self.directory.mkdir()
        self.config = self.directory / "compose.yaml"
        self.config.write_text("services: {}\n")
        self.override = self.directory / "compose.override.yaml"
        self.override.write_text("services: {}\n")

    def container(self, name="project", directory=None, files=None, oneoff=False):
        """Build a container with Compose labels and no running-state assumption."""
        labels = {
            "com.docker.compose.project": name,
            "com.docker.compose.project.working_dir": str(directory or self.directory),
            "com.docker.compose.project.config_files": files or f"{self.config},{self.override}",
        }
        if oneoff:
            labels["com.docker.compose.oneoff"] = "True"
        return {"Config": {"Labels": labels}, "State": {"Status": "exited"}}

    def discover(self, containers):
        """Return fixture containers for the discovery Docker calls."""
        def docker(directory, *args, **kwargs):
            """Answer the container listing and inspection calls."""
            if args[0] == "ps":
                self.assertIn("--all", args)
                return "id\n" if containers else ""
            self.assertEqual(args[0], "inspect")
            return json.dumps(containers)
        with mock.patch.dict(self.context, {"docker": docker}):
            return self.module["discover_stacks"]()

    def test_stopped_project_and_override(self):
        """Discover stopped projects once and retain project and file options."""
        self.assertEqual(self.discover([self.container(), self.container()]), ["project"])
        directory = self.module["stack_dir"](self.root, "project")
        self.assertEqual(directory, self.directory)
        self.assertEqual(self.module["compose_command"](directory, ["ps"]), [
            "docker", "compose", "--project-name", "project", "--project-directory", str(self.directory), "--file", str(self.config),
            "--file", str(self.override), "ps",
        ])

    def test_invalid_or_inconsistent_labels_stop_discovery(self):
        """Reject unavailable files and projects with conflicting labels."""
        for containers in ([self.container(files="/missing/compose.yaml")],
                           [self.container(), self.container(files=str(self.config))],
                           [self.container(), self.container(name="other")]):
            with self.subTest(containers=containers), self.assertRaises(self.module["ComposeError"]):
                self.discover(containers)

    def test_oneoff_containers_do_not_create_projects(self):
        """Ignore one-off containers when identifying managed projects."""
        self.assertEqual(self.discover([self.container(oneoff=True)]), [])

    def test_selectors_cannot_be_combined(self):
        """Reject an ambiguous request for both discovery and a named list."""
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            self.module["main"](["-a", "-l", "test", "ps"])

    def test_update_uses_discovery_without_changing_update_options(self):
        """Pass discovered projects to the existing update implementation."""
        update = mock.Mock(return_value=0)
        with mock.patch.dict(self.context, {
            "read_config": lambda: (self.root, ["configured"], {}, {"watch_seconds": 10}),
            "discover_stacks": lambda: ["project"],
            "update": update,
        }):
            self.assertEqual(self.module["main"](["-a", "update", "--sequential"]), 0)
        update.assert_called_once_with(["project"], self.root, {"watch_seconds": 10},
                                       pull_only=False, force_build=False, quiet=False, sequential=True)


if __name__ == "__main__":
    unittest.main()
