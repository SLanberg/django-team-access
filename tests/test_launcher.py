"""Launcher behavior with isolated engine commands; never starts real containers."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class LauncherTests(unittest.TestCase):
    def run_launcher(self, *, ready=False, start_fails=False):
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
                ["/bin/bash", str(root / "start_server.command")],
                env={**os.environ, "PATH": f"{root}:/usr/bin:/bin",
                     "CALLS": str(root / "calls"), "ENGINE_READY": str(root / "ready")},
                capture_output=True, text=True, timeout=10,
            )
            return result, (root / "calls").read_text().splitlines()

    def test_unavailable_engine_starts_colima_and_selects_its_context(self):
        # Catches stopping at a missing Desktop app or using the old Docker context.
        result, calls = self.run_launcher()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("colima start", calls)
        self.assertIn("docker context use colima", calls)
        self.assertLess(calls.index("colima start"), calls.index("docker context use colima"))
        self.assertIn("docker compose up -d --remove-orphans --wait --wait-timeout 90 production staging", calls)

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

    def test_both_databases_are_checked_and_both_urls_are_printed(self):
        # Catches launching an environment without migration preflight or hiding its URL.
        result, calls = self.run_launcher(ready=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for service in ('production', 'staging'):
            self.assertTrue(any(line.startswith(
                f'docker compose run --rm --no-deps -T {service} python -c '
            ) for line in calls), calls)
        self.assertIn('production > http://127.0.0.1:4242/admin/', result.stdout)
        self.assertIn('staging > http://127.0.0.1:4343/admin/', result.stdout)
