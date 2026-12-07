"""Launcher behavior with isolated engine commands; never starts real containers."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class LauncherTests(unittest.TestCase):
    def run_launcher(self, *, ready=False, start_fails=False, setup_fails=False, running=False, arguments=()):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            launcher = Path(__file__).resolve().parents[1] / "start_server.command"
            (root / "start_server.command").write_text(launcher.read_text())
            (root / ".env").write_text("DJANGO_SECRET_KEY=test\n")
            commands = {
                "uname": "echo Darwin\n",
                "colima": 'echo "colima $*" >> "$CALLS"\n'
                + ('echo "Colima failed"; exit 1\n' if start_fails else 'touch "$ENGINE_READY"\n'),
                "docker": '''echo "docker $*" >> "$CALLS"
case "$*" in
  "info") test -f "$ENGINE_READY" ;;
  "context use colima") exit 0 ;;
  "compose run --rm staging python manage.py setup_staging")
    if [ "$SETUP_FAILS" = 1 ]; then echo "Staging setup failed"; exit 1; fi ;;
  "compose ps -q "*)
    if [ "$APPS_RUNNING" = 1 ]; then echo container-id; fi ;;
  "inspect "*) echo running:healthy ;;
  "compose port production 8000") echo 127.0.0.1:4242 ;;
  "compose port staging 8000") echo 127.0.0.1:4343 ;;
  "compose "*) exit 0 ;;
  *) exit 1 ;;
esac
''',
            }
            for name, body in commands.items():
                path = root / name
                path.write_text("#!/bin/bash\n" + body)
                path.chmod(0o755)
            if ready:
                (root / "ready").touch()
            result = subprocess.run(
                ["/bin/bash", str(root / "start_server.command"), *arguments],
                env={**os.environ, "PATH": f"{root}:/usr/bin:/bin",
                     "CALLS": str(root / "calls"), "ENGINE_READY": str(root / "ready"),
                     "SETUP_FAILS": "1" if setup_fails else "0",
                     "APPS_RUNNING": "1" if running else "0"},
                capture_output=True, text=True, timeout=10,
            )
            return result, (root / "calls").read_text().splitlines()

    def test_available_engine_does_not_start_or_switch_runtimes(self):
        # Catches unnecessarily changing a working Docker setup.
        result, calls = self.run_launcher(ready=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("colima start", calls)
        self.assertNotIn("docker context use colima", calls)

    def test_colima_start_failure_stops_before_building(self):
        # Catches proceeding to container operations after runtime startup fails.
        result, calls = self.run_launcher(start_fails=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Colima failed", result.stdout)
        self.assertNotIn("docker compose build production staging", calls)

    def test_staging_demo_is_initialized_before_applications_start(self):
        """Catches starting the admin against an uninitialized staging database."""
        result, calls = self.run_launcher(ready=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        setup = calls.index("docker compose run --rm staging python manage.py setup_staging")
        launch = next(index for index, call in enumerate(calls) if call.startswith("docker compose up "))
        self.assertLess(setup, launch)

    def test_setup_failure_stops_launch_without_reporting_ready(self):
        """Catches hiding migration or seed failures behind a successful launch message."""
        result, calls = self.run_launcher(ready=True, setup_fails=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Staging setup failed", result.stdout)
        self.assertNotIn("Ready", result.stdout)
        self.assertFalse(any(call.startswith("docker compose up ") for call in calls))

    def test_staging_only_launch_does_not_build_or_start_production(self):
        """Catches requiring a production setup before a reviewer can run the demo."""
        result, calls = self.run_launcher(ready=True, arguments=("--staging",))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("docker compose build staging", calls)
        self.assertIn("docker compose run --rm staging python manage.py setup_staging", calls)
        self.assertFalse(any("production" in call for call in calls))
        self.assertIn("http://127.0.0.1:4343/admin/", result.stdout)

    def test_running_environments_show_links_and_management_without_recreating(self):
        """Catches rebuilding or reseeding an already healthy environment on rerun."""
        result, calls = self.run_launcher(ready=True, running=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Already running", result.stdout)
        self.assertIn("http://127.0.0.1:4242/admin/", result.stdout)
        self.assertIn("http://127.0.0.1:4343/admin/", result.stdout)
        self.assertIn("docker compose down", result.stdout)
        self.assertIn("./start_server.command", result.stdout)
        self.assertFalse(any(call.startswith(("docker compose build", "docker compose run", "docker compose up")) for call in calls))
