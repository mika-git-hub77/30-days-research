import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
LAST30DAYS_SCRIPT = REPO_ROOT / "skills" / "last30days" / "scripts" / "last30days.py"


def run_last30days(topic: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(LAST30DAYS_SCRIPT), topic, "--mock", "--emit=json"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class LastRunStateTests(unittest.TestCase):
    def test_empty_config_override_disables_last_run_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            env = os.environ.copy()
            env["HOME"] = str(home)
            env["LAST30DAYS_CONFIG_DIR"] = ""

            result = run_last30days("synthetic eval query", env)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / ".config" / "last30days" / "last-run.json").exists())

    def test_custom_config_override_writes_last_run_to_custom_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / "custom-config"
            env = os.environ.copy()
            env["HOME"] = str(Path(tmp) / "home")
            env["LAST30DAYS_CONFIG_DIR"] = str(config_dir)

            result = run_last30days("custom config query", env)

            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads((config_dir / "last-run.json").read_text())
            self.assertEqual(payload["topic"], "custom config query")
            self.assertGreaterEqual(payload["total"], 0)

    def test_hook_reads_last_run_from_custom_config_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / "custom-config"
            config_dir.mkdir()
            (config_dir / "last-run.json").write_text(
                json.dumps(
                    {
                        "topic": "custom hook query",
                        "timestamp": "2026-04-30T00:00:00+00:00",
                        "sources": {"reddit": 2},
                        "total": 2,
                    }
                )
            )
            env = os.environ.copy()
            env["HOME"] = str(Path(tmp) / "home")
            env["LAST30DAYS_CONFIG_DIR"] = str(config_dir)

            result = subprocess.run(
                ["bash", "hooks/scripts/check-config.sh"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('Last run: "custom hook query"', result.stdout)

    @staticmethod
    def _extract_source_count(output: str) -> int:
        match = re.search(r"Ready — (\d+) sources active", output)
        if not match:
            raise AssertionError(f"Could not find source count in: {repr(output[:200])}")
        return int(match.group(1))

    def _run_hook(self, tmp: str, env_overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["HOME"] = str(Path(tmp) / "home")
        env["SETUP_COMPLETE"] = "true"
        # Strip credentials that could bleed in from the test-runner environment
        # and corrupt source-count baseline comparisons.
        for key in ("AUTH_TOKEN", "CT0", "XAI_API_KEY", "BSKY_HANDLE", "EXA_API_KEY", "SCRAPECREATORS_API_KEY"):
            env.pop(key, None)
        env.update(env_overrides)
        return subprocess.run(
            ["bash", "hooks/scripts/check-config.sh"],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_x_not_counted_with_only_auth_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            neither = self._extract_source_count(
                self._run_hook(tmp, {}).stdout
            )
            only_auth = self._extract_source_count(
                self._run_hook(tmp, {"AUTH_TOKEN": "test_auth"}).stdout
            )
            self.assertEqual(
                only_auth, neither,
                "X should not be counted when only AUTH_TOKEN is set (CT0 missing)",
            )

    def test_x_not_counted_with_only_ct0(self):
        with tempfile.TemporaryDirectory() as tmp:
            neither = self._extract_source_count(
                self._run_hook(tmp, {}).stdout
            )
            only_ct0 = self._extract_source_count(
                self._run_hook(tmp, {"CT0": "test_ct0"}).stdout
            )
            self.assertEqual(
                only_ct0, neither,
                "X should not be counted when only CT0 is set (AUTH_TOKEN missing)",
            )

    def test_x_counted_when_both_auth_token_and_ct0(self):
        with tempfile.TemporaryDirectory() as tmp:
            neither = self._extract_source_count(
                self._run_hook(tmp, {}).stdout
            )
            both = self._extract_source_count(
                self._run_hook(tmp, {"AUTH_TOKEN": "test_auth", "CT0": "test_ct0"}).stdout
            )
            self.assertEqual(
                both, neither + 1,
                "X should add 1 source when both AUTH_TOKEN and CT0 are set",
            )


if __name__ == "__main__":
    unittest.main()
