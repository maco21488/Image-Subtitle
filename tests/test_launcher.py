import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("portable_launcher", ROOT / "portable" / "launcher.py")
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)


class NeedsSetupTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.app = Path(self._dir.name, "app")
        self.home = Path(self._dir.name, "home")
        (self.home / "python").mkdir(parents=True)
        self.app.mkdir()
        (self.app / "requirements.txt").write_text("numpy\n")

    def _install(self, requirements="numpy\n"):
        (self.home / "python" / "python.exe").write_text("")
        (self.home / "requirements.installed.txt").write_text(requirements)

    def test_first_launch_needs_setup(self):
        self.assertTrue(launcher.needs_setup(str(self.app), str(self.home)))

    def test_nothing_to_do_once_installed(self):
        self._install()
        self.assertFalse(launcher.needs_setup(str(self.app), str(self.home)))

    def test_changed_requirements_run_setup_again(self):
        self._install("numpy\nscipy\n")
        self.assertTrue(launcher.needs_setup(str(self.app), str(self.home)))

    def test_missing_python_runs_setup_again(self):
        self._install()
        (self.home / "python" / "python.exe").unlink()
        self.assertTrue(launcher.needs_setup(str(self.app), str(self.home)))


class CommandTests(unittest.TestCase):
    def test_setup_runs_the_bundled_bootstrap_script(self):
        command = launcher.setup_command(r"C:\Editor", r"C:\Editor\app", r"C:\Data")
        self.assertEqual(command[command.index("-File") + 1], os.path.join(r"C:\Editor", "bootstrap.ps1"))
        self.assertEqual(command[command.index("-AppDir") + 1], r"C:\Editor\app")
        self.assertEqual(command[command.index("-DataDir") + 1], r"C:\Data")

    def test_the_editor_starts_without_a_console_from_the_installed_python(self):
        command = launcher.start_command(r"C:\Editor", r"C:\Editor\app", r"C:\Data")
        self.assertEqual(command, [os.path.join(r"C:\Data", "python", "pythonw.exe"), os.path.join(r"C:\Editor\app", "run.py")])


if __name__ == "__main__":
    unittest.main()
