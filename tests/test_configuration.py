"""Exercise configuration parsing and isolated upgrade paths without Docker."""
import json
import os
import pathlib
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


class ConfigurationTests(unittest.TestCase):
    """Check INI parsing and safety of the upgrade conversion."""

    def setUp(self):
        """Create an isolated root and stub external commands."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.home = self.root / "root"
        self.home.mkdir()
        (self.home / "bin").mkdir()
        (self.home / ".docker-tools").mkdir()
        self.config = self.home / ".docker-tools/compose-all.conf"
        self.executable = self.home / "bin/compose-all"
        self.executable.write_text("old command\n")
        self.fakebin = self.root / "fakebin"
        self.fakebin.mkdir()
        for name in ("mktemp", "date", "tar", "gzip", "install", "rm"):
            (self.fakebin / name).symlink_to(shutil.which(name))
        identity = self.fakebin / "id"
        identity.write_text('#!/bin/sh\nprintf "0\\n"\n')
        identity.chmod(0o755)
        python = self.fakebin / "python3"
        python.write_text('#!/bin/sh\ncase "$2" in *"(3, 11)"*) [ "${NO_TOML_PYTHON:-}${VERSIONED_TOML:-}" != "" ] && exit 1 ;; esac\nexec "' + sys.executable + '" "$@"\n')
        python.chmod(0o755)
        versioned = self.fakebin / "python3.11"
        self.toml_python = sys.executable if sys.version_info >= (3, 11) else shutil.which("python3.11")
        versioned.write_text('#!/bin/sh\n[ "${NO_TOML_PYTHON:-}" = 1 ] && exit 1\nexec "' + (self.toml_python or "/nonexistent") + '" "$@"\n')
        versioned.chmod(0o755)
        curl = self.fakebin / "curl"
        curl.write_text('#!/bin/sh\nexec /bin/cp "$SOURCE_COMMAND" "$4"\n')
        curl.chmod(0o755)
        script = (ROOT / "upgrade-legacy.sh").read_text()
        script = script.replace("base=/root\n", "base=" + str(self.home) + "\n")
        script = script.replace("/usr/local/bin/compose-all", str(self.root / "local/compose-all"))
        self.upgrade = self.root / "upgrade.sh"
        self.upgrade.write_text(script)

    def upgrade_run(self, no_toml=False, versioned_toml=False):
        """Run the installer against fixtures and capture its output."""
        env = os.environ.copy()
        env.update(PATH=str(self.fakebin), SOURCE_COMMAND=str(ROOT / "compose-all"))
        if no_toml:
            env["NO_TOML_PYTHON"] = "1"
        if versioned_toml:
            env["VERSIONED_TOML"] = "1"
        return subprocess.run(["/bin/sh", str(self.upgrade)], env=env, text=True, capture_output=True)

    def parsed(self):
        """Read the fixture configuration using the actual command."""
        module = runpy.run_path(str(ROOT / "compose-all"), run_name="compose_all_test")
        reader = module["read_config"]
        reader.__globals__["CONFIG"] = self.config
        return reader()

    def test_bash_conversion_and_backup(self):
        """Convert literal Bash lists and retain restorable originals."""
        original = 'COMPOSE_BASE_DIR="/srv/docker"\nSERVIZI=(db web)\nSERVIZI_REDUCED=(db)\nCOMPOSE_UPDATE_WATCH_SECONDS=15\n'
        self.config.write_text(original)
        helper = self.home / "bin/compose-all-check-build"
        helper.write_text("legacy helper")
        result = self.upgrade_run(no_toml=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        base, services, lists, options = self.parsed()
        self.assertEqual((str(base), services, lists["REDUCED"], options["watch_seconds"]), ("/srv/docker", ["db", "web"], ["db"], 15))
        self.assertFalse(helper.exists())
        backup, = self.home.glob("compose-all-backup-*.tar.gz")
        with tarfile.open(backup) as archive:
            self.assertEqual(archive.extractfile(str(self.config).lstrip('/')).read().decode(), original)
            self.assertEqual(archive.extractfile(str(helper).lstrip('/')).read().decode(), "legacy helper")

    def test_toml_conversion(self):
        """Preserve supported values and literal percent characters."""
        if not self.toml_python:
            self.skipTest("Python 3.11 or later is required for this conversion test")
        self.config.write_text('compose_base_dir = "/srv/100%"\nservices = ["db", "web"]\n[lists]\nsmall = ["db"]\n[update]\nparallel = false\nextra_space_paths = ["/srv/data"]\n')
        result = self.upgrade_run(versioned_toml=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        base, services, lists, options = self.parsed()
        self.assertEqual((str(base), services, lists["SMALL"]), ("/srv/100%", ["db", "web"], ["db"]))
        self.assertEqual(options, {"parallel": False, "extra_space_paths": ["/srv/data"]})

    def test_ini_preserved_without_toml_interpreter(self):
        """Validate an INI file without rewriting its content."""
        original = '[compose-all]\ncompose_base_dir = /srv/docker\nservices =\n    db\n'
        self.config.write_text(original)
        result = self.upgrade_run(no_toml=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config.read_text(), original)

    def test_failures_leave_originals_untouched(self):
        """Reject unsafe or unconvertible input before backup and installation."""
        cases = [
            ('COMPOSE_BASE_DIR="/srv"\nSERVIZI=($(id))\n', False),
            ('compose_base_dir = "/srv"\nservices = ["db"]\nunknown = 1\n', False),
            ('compose_base_dir = "/srv"\nservices = ["db"]\n', True),
            ('[compose-all]\ncompose_base_dir = /srv\nservices =\n    db\n[update]\nparallel = perhaps\n', False),
            ('compose_base_dir = "/srv"\nservices = ["#not-a-comment"]\n', False),
            ('compose_base_dir = "/srv"\nservices = ["foo\\u2028bar"]\n', False),
            ('[compose-all]\ncompose_base_dir = /srv\nservices =\n    db\n[update]\nwatch_seconds = 0\n', False),
            ('[compose-all]\ncompose_base_dir = /srv\nservices =\n    db\nservices = other\n', False),
        ]
        for source, no_toml in cases:
            with self.subTest(source=source):
                self.config.write_text(source)
                result = self.upgrade_run(no_toml=no_toml)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.config.read_text(), source)
                self.assertEqual(self.executable.read_text(), "old command\n")
                self.assertEqual(list(self.home.glob("compose-all-backup-*.tar.gz")), [])

    def test_local_install_preserves_legacy_helpers(self):
        """Leave helpers alone when the selected installation is elsewhere."""
        self.executable.unlink()
        local = self.root / "local/compose-all"
        local.parent.mkdir()
        local.write_text("old local command")
        helper = self.home / "bin/compose-all-check-build"
        helper.write_text("unrelated helper")
        self.config.write_text('[compose-all]\ncompose_base_dir = /srv\nservices =\n    db\n')
        result = self.upgrade_run(no_toml=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(helper.read_text(), "unrelated helper")

    def test_build_reference_with_registry_qualifier(self):
        """Resolve registry URLs without changing selective build decisions."""
        module = runpy.run_path(str(ROOT / "compose-all"), run_name="compose_all_test")
        check = module["check_builds"]
        context = check.__globals__
        image_id = "sha256:" + "a" * 64
        digest = "sha256:" + "b" * 64
        record = {
            "Status": "completed",
            "Labels": [
                {"Name": "com.docker.compose.project", "Value": "project"},
                {"Name": "com.docker.compose.service", "Value": "app"},
            ],
            "Attachments": [{"Digest": image_id}],
            "Materials": [{
                "URI": "pkg:docker/team/base@stable?repository_url=https%3A%2F%2Fregistry.example&platform=linux%2Famd64",
                "Digests": [digest],
            }],
        }
        references = []

        def fake_run(args, **kwargs):
            """Return image history and a matching platform manifest."""
            if args[:3] == ["docker", "image", "inspect"]:
                data = [{"Identity": {"Build": [{"Ref": "reference"}]}}]
            elif args[2:4] == ["history", "inspect"]:
                data = record
            else:
                references.append(args[-1])
                data = {"digest": digest}
            return subprocess.CompletedProcess(args, 0, json.dumps(data), "")

        config = {"name": "project", "services": {"app": {"build": "."}}}
        inspected = subprocess.CompletedProcess([], 0, image_id, "")
        with mock.patch.dict(context, {
            "stack_dir": lambda base, stack: self.root,
            "compose_config": lambda directory: config,
            "run": fake_run,
        }), mock.patch.object(context["subprocess"], "run", return_value=inspected):
            results = check(["stack"], self.root, self.root)
        self.assertEqual(references, ["registry.example/team/base:stable"])
        self.assertFalse(results["stack"]["app"]["selected"])


if __name__ == "__main__":
    unittest.main()
