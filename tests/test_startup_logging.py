"""Check startup decisions and the diagnostics recorded for them."""
import json
import pathlib
import runpy
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


class StartupLoggingTests(unittest.TestCase):
    """Exercise startup selection without invoking Docker."""

    def setUp(self):
        """Prepare an isolated project and matching stored state."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.module = runpy.run_path(str(ROOT / "compose-all"), run_name="compose_all_test")
        self.select = self.module["select_startup"]
        self.context = self.select.__globals__
        self.digest = "sha256:" + "a" * 64
        self.config = {"name": "project", "services": {"web": {"image": "example/web:latest", "platform": "linux/amd64"}}}
        self.groups = {"web": [{
            "Id": "container-id",
            "Image": "container-image-id",
            "Config": {"Labels": {"com.docker.compose.config-hash": "hash"}},
            "ImageManifestDescriptor": {"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": self.digest},
        }]}
        self.state = self.module["state_file"](self.root, self.root, "project")
        self.state.write_text(json.dumps({"config_sha256": self.module["config_fingerprint"](self.config)}))
        self.platform_image = self.digest

    def run_selection(self, built=False):
        """Select the fixture stack and return its diagnostic records."""
        def docker(directory, *args, **kwargs):
            """Return fixture config and platform image data."""
            if args[:2] == ("compose", "config"):
                return "web hash\n"
            if args[:2] == ("image", "inspect"):
                if isinstance(self.platform_image, Exception):
                    raise self.platform_image
                return self.platform_image
            self.fail("unexpected Docker call: " + repr(args))

        with mock.patch.dict(self.context, {
            "stack_dir": lambda base, stack: self.root,
            "snapshot": lambda directory: (self.config, self.groups),
            "docker": docker,
        }):
            selected = self.select(["stack"], self.root, self.root, self.root, {"stack": built})
        records = [json.loads(line) for line in (self.root / "startup-stack.jsonl").read_text().splitlines()]
        return selected, records

    def test_matching_manifest_skips_and_records_comparison(self):
        """Record both digest operands when a stack does not need startup."""
        self.module["log_image_snapshot"](self.root, "stack", self.config, {"web": "old-id"}, "before pull")
        self.module["log_image_snapshot"](self.root, "stack", self.config, {"web": "new-id"}, "after pull")
        selected, records = self.run_selection()
        self.assertEqual(selected, [])
        snapshots = [item for item in records if item["event"] == "image snapshot"]
        self.assertEqual([item["image_id"] for item in snapshots], ["old-id", "new-id"])
        comparison = next(item for item in records if item["event"] == "manifest comparison")
        self.assertEqual(comparison["platform"], "linux/amd64")
        self.assertEqual(comparison["platform_source"], "service")
        self.assertEqual(comparison["container_manifest_digest"], self.digest)
        self.assertEqual(comparison["inspected_platform_image_id"], self.digest)
        self.assertEqual(comparison["container_image_id"], "container-image-id")
        self.assertTrue(comparison["matched"])
        self.assertFalse(records[-1]["selected"])

    def test_changed_manifest_selects_stack(self):
        """Select and explain a platform image mismatch."""
        self.platform_image = "sha256:" + "b" * 64
        selected, records = self.run_selection()
        self.assertEqual(selected, ["stack"])
        self.assertFalse(next(item for item in records if item["event"] == "manifest comparison")["matched"])
        self.assertEqual(records[-2]["reason"], "platform image comparison differs")
        self.assertTrue(records[-1]["selected"])

    def test_missing_descriptor_selects_conservatively(self):
        """Keep the conservative decision when the descriptor is unavailable."""
        self.groups["web"][0].pop("ImageManifestDescriptor")
        selected, records = self.run_selection()
        self.assertEqual(selected, ["stack"])
        self.assertEqual(records[-2]["reason"], "container manifest descriptor unavailable or unsupported")
        self.assertFalse(any(item["event"] == "manifest comparison" for item in records))

    def test_inspection_failure_selects_conservatively(self):
        """Record an inspection error while keeping the conservative selection."""
        self.platform_image = self.module["ComposeError"]("inspection failed")
        selected, records = self.run_selection()
        self.assertEqual(selected, ["stack"])
        self.assertEqual(records[-2]["reason"], "startup check failed")
        self.assertEqual(records[-2]["error_type"], "ComposeError")
        self.assertTrue(records[-1]["selected"])

    def test_missing_image_id_is_recorded_as_unknown(self):
        """Preserve a failed local image inspection as null in the snapshot."""
        self.module["log_image_snapshot"](self.root, "stack", self.config, {"web": None}, "before pull")
        record = json.loads((self.root / "startup-stack.jsonl").read_text())
        self.assertIsNone(record["image_id"])

    def test_configuration_short_circuits_further_checks(self):
        """Report a changed fingerprint without doing additional Docker checks."""
        self.state.write_text(json.dumps({"config_sha256": "older"}))
        selected, records = self.run_selection()
        self.assertEqual(selected, ["stack"])
        self.assertEqual(records[-2]["reason"], "stored configuration changed or unavailable")
        self.assertFalse(any(item["event"] == "manifest comparison" for item in records))

    def test_build_short_circuits_further_checks(self):
        """Keep a completed build as a reason to start the stack."""
        selected, records = self.run_selection(built=True)
        self.assertEqual(selected, ["stack"])
        self.assertEqual(records[-2]["reason"], "build completed")
        self.assertFalse(any(item["event"] == "manifest comparison" for item in records))


if __name__ == "__main__":
    unittest.main()
