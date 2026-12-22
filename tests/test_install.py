"""Exercise the unified installer in isolated directories with a real terminal."""
import errno
import fcntl
import os
import pathlib
import pty
import select
import shutil
import subprocess
import sys
import tarfile
import tempfile
import termios
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class InstallerTests(unittest.TestCase):
    """Verify installation, upgrades and confirmation without touching the host."""

    def setUp(self):
        """Prepare private paths and stub downloads and system utilities."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.fakebin = self.root / "bin"
        self.fakebin.mkdir()
        for name in ("mktemp", "tar", "gzip", "install", "mkdir", "mv", "rm", "date", "uname"):
            (self.fakebin / name).symlink_to(shutil.which(name))
        identity = self.fakebin / "id"
        identity.write_text('#!/bin/sh\nprintf "%s\\n" "${TEST_UID:-0}"\n')
        identity.chmod(0o755)
        python = self.fakebin / "python3"
        python.write_text('#!/bin/sh\n[ "${TEST_OLD_PYTHON:-}" = 1 ] && [ "$1" = -c ] && exit 1\nexec "' + sys.executable + '" "$@"\n')
        python.chmod(0o755)
        curl = self.fakebin / "curl"
        curl.write_text('''#!/bin/sh
case "$2" in
    https://api.github.com/repos/*/commits/main)
        printf '%s\\n' '{"sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","commit":{"committer":{"date":"2026-12-19T14:32:00Z"}}}' > "$4"
        exit 0 ;;
    */compose-all.conf.sample)
        source=$SOURCE_SAMPLE
        if [ -n "${TEST_CONFIG_RACE:-}" ]; then
            /bin/mkdir -p "${TEST_CONFIG_RACE%/*}"
            printf 'created concurrently\n' > "$TEST_CONFIG_RACE"
        fi
        ;;
    */compose-all) source=$SOURCE_COMMAND ;;
    *) exit 1 ;;
esac
exec /bin/cp "$source" "$4"
''')
        curl.chmod(0o755)
        self.system_command = self.root / "system/bin/compose-all"
        script = (ROOT / "install.sh").read_text().replace(
            "/usr/local/bin/compose-all", str(self.system_command)
        )
        self.script = self.root / "install.sh"
        self.script.write_text(script)
        self.config = self.home / ".docker-tools/compose-all.conf"
        self.env = os.environ.copy()
        self.env.update({
            "HOME": str(self.home),
            "PATH": str(self.fakebin),
            "TMPDIR": str(self.root),
            "SOURCE_COMMAND": str(ROOT / "compose-all"),
            "SOURCE_SAMPLE": str(ROOT / "compose-all.conf.sample"),
        })

    def run_installer(self, answer="y", pipe=False):
        """Run the installer with a controlling terminal and capture its output."""
        master, slave = pty.openpty()

        def set_terminal():
            """Give the child a controlling terminal for /dev/tty."""
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        command = ["/bin/sh", str(self.script)]
        if pipe:
            command = ["/bin/sh", "-c", '/bin/cat "$1" | /bin/sh', "sh", str(self.script)]
        process = subprocess.Popen(
            command, stdin=slave, stdout=slave, stderr=slave,
            env=self.env, preexec_fn=set_terminal,
        )
        os.close(slave)
        self.addCleanup(os.close, master)
        os.write(master, (answer + "\n").encode())
        chunks = []
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(master, 8192)
                except OSError as error:
                    if error.errno == errno.EIO:
                        break
                    raise
                if not chunk:
                    break
                chunks.append(chunk)
            if process.poll() is not None and not ready:
                break
        else:
            process.kill()
            self.fail("installer did not exit")
        return process.wait(), b"".join(chunks).decode(errors="replace")

    def test_first_install_from_pipe(self):
        """Ask on the terminal and create a command and sample configuration."""
        code, output = self.run_installer(pipe=True)
        self.assertEqual(code, 0, output)
        self.assertIn("Proceed? [y/N]", output)
        self.assertIn('VERSION = "2026-12-19_1432"', self.system_command.read_text())
        self.assertIn('REVISION = "' + 'a' * 40 + '"', self.system_command.read_text())
        self.assertIn("Available version (UTC): 2026-12-19_1432", output)
        self.assertEqual(self.config.read_bytes(), (ROOT / "compose-all.conf.sample").read_bytes())
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertIn("Docker is unavailable", output)

    def test_existing_ini_is_not_rewritten(self):
        """Back up the command and preserve the original config and metadata."""
        command = self.home / "bin/compose-all"
        command.parent.mkdir()
        command.write_text("old command\n")
        self.config.parent.mkdir()
        original = b'[compose-all]\ncompose_base_dir = /srv/docker\nservices =\n    web\n'
        self.config.write_bytes(original)
        self.config.chmod(0o640)
        before = self.config.stat().st_mtime_ns
        code, output = self.run_installer()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.config.stat().st_mtime_ns, before)
        self.assertIn('VERSION = "2026-12-19_1432"', command.read_text())
        self.assertIn("Installed version: unknown", output)
        backup, = self.home.glob("compose-all-backup-*.tar.gz")
        with tarfile.open(backup) as archive:
            self.assertEqual(archive.extractfile(str(command).lstrip('/')).read(), b"old command\n")
            self.assertEqual(archive.extractfile(str(self.config).lstrip('/')).read(), original)

    def test_declining_makes_no_changes(self):
        """Cancel before backups or destination creation."""
        code, output = self.run_installer(answer="n")
        self.assertEqual(code, 0, output)
        self.assertIn("Cancelled", output)
        self.assertFalse(self.system_command.exists())
        self.assertFalse(self.config.exists())
        self.assertEqual(list(self.home.glob("compose-all-backup-*.tar.gz")), [])

    def test_up_to_date_skips_confirmation_and_backup(self):
        """Keep an identical installed command without asking or backing it up."""
        code, output = self.run_installer()
        self.assertEqual(code, 0, output)
        before = self.system_command.stat().st_mtime_ns
        code, output = self.run_installer(answer="n")
        self.assertEqual(code, 0, output)
        self.assertIn("already up to date", output)
        self.assertNotIn("Proceed?", output)
        self.assertEqual(self.system_command.stat().st_mtime_ns, before)
        self.assertEqual(list(self.home.glob("compose-all-backup-*.tar.gz")), [])

    def test_changed_command_with_same_version_upgrades(self):
        """Detect changes even if the displayed minute is unchanged."""
        code, output = self.run_installer()
        self.assertEqual(code, 0, output)
        self.config.write_text('[compose-all]\ncompose_base_dir = /srv/docker\nservices =\n    web\n')
        with self.system_command.open("a") as command:
            command.write("\n# local change\n")
        code, output = self.run_installer()
        self.assertEqual(code, 0, output)
        self.assertIn("Installed version: 2026-12-19_1432", output)
        self.assertIn("Available version (UTC): 2026-12-19_1432", output)
        self.assertNotIn("# local change", self.system_command.read_text())
        self.assertEqual(len(list(self.home.glob("compose-all-backup-*.tar.gz"))), 1)

    def test_missing_terminal_fails_without_changes(self):
        """Never interpret piped script input as user confirmation."""
        result = subprocess.run(
            ["/bin/sh", str(self.script)], env=self.env, text=True,
            capture_output=True, start_new_session=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("interactive terminal", result.stderr)
        self.assertFalse(self.system_command.exists())
        self.assertFalse(self.config.exists())

    def test_invalid_existing_config_stops_upgrade(self):
        """Keep an unsupported old config and executable untouched."""
        command = self.home / "bin/compose-all"
        command.parent.mkdir()
        command.write_text("old command\n")
        self.config.parent.mkdir()
        original = b'compose_base_dir = "/srv"\nservices = ["web"]\n'
        self.config.write_bytes(original)
        code, output = self.run_installer()
        self.assertNotEqual(code, 0, output)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(command.read_text(), "old command\n")
        self.assertEqual(list(self.home.glob("compose-all-backup-*.tar.gz")), [])

    def test_non_root_install_uses_home(self):
        """Install to the user's local bin when running without root."""
        self.env["TEST_UID"] = "1000"
        code, output = self.run_installer()
        self.assertEqual(code, 0, output)
        self.assertTrue((self.home / ".local/bin/compose-all").is_file())
        self.assertFalse(self.system_command.exists())

    def test_existing_config_created_during_download_is_not_overwritten(self):
        """Stop when another process creates the configuration during installation."""
        self.env["TEST_CONFIG_RACE"] = str(self.config)
        code, output = self.run_installer()
        self.assertNotEqual(code, 0, output)
        self.assertEqual(self.config.read_text(), "created concurrently\n")
        self.assertFalse(self.system_command.exists())

    def test_multiple_installations_stop_before_changes(self):
        """Reject ambiguous installations before attempting to prompt."""
        legacy = self.home / "bin/compose-all"
        legacy.parent.mkdir()
        legacy.write_text("legacy\n")
        self.system_command.parent.mkdir(parents=True)
        self.system_command.write_text("system\n")
        code, output = self.run_installer()
        self.assertNotEqual(code, 0, output)
        self.assertIn("multiple installations", output)
        self.assertEqual(legacy.read_text(), "legacy\n")
        self.assertEqual(self.system_command.read_text(), "system\n")

    def test_docker_requirements_are_reported_without_starting_containers(self):
        """Check Docker prerequisites with read-only commands before installation."""
        docker = self.fakebin / "docker"
        docker.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$TEST_DOCKER_LOG"
case "$1:$2:$3" in
    compose:version:) exit 0 ;;
    compose:up:--help) printf '  --wait\\n'; exit 0 ;;
    buildx:version:) exit 1 ;;
    info::) exit 1 ;;
    *) exit 1 ;;
esac
''')
        docker.chmod(0o755)
        log = self.root / "docker.log"
        self.env["TEST_DOCKER_LOG"] = str(log)
        code, output = self.run_installer(answer="n")
        self.assertEqual(code, 0, output)
        self.assertIn("Docker Buildx is unavailable", output)
        self.assertIn("Docker daemon is unavailable", output)
        self.assertEqual(log.read_text().splitlines(), [
            "compose version", "compose up --help", "buildx version", "info",
        ])
        self.assertFalse(self.system_command.exists())

    def test_python_too_old_stops_before_changes(self):
        """Reject an unsupported Python interpreter during preflight."""
        self.env["TEST_OLD_PYTHON"] = "1"
        code, output = self.run_installer()
        self.assertNotEqual(code, 0, output)
        self.assertIn("Python 3.8 or later is required", output)
        self.assertFalse(self.system_command.exists())
        self.assertFalse(self.config.exists())

    def test_macos_preflight_path(self):
        """Exercise the macOS OS check with isolated Linux test fixtures."""
        uname = self.fakebin / "uname"
        uname.unlink()
        uname.write_text('#!/bin/sh\nprintf "Darwin\\n"\n')
        uname.chmod(0o755)
        code, output = self.run_installer()
        self.assertEqual(code, 0, output)
        self.assertTrue(self.system_command.exists())


if __name__ == "__main__":
    unittest.main()
