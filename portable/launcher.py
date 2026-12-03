"""MangaEditor.exe: installs Python and the AI packages on first launch, then starts the editor.

Needs only the standard library, so the exe stays small. The app itself runs from source with the
Python it installs into %LOCALAPPDATA%\\MangaEditor, because PyTorch cannot be bundled or installed
into a frozen app.
"""
import ctypes
import os
import subprocess
import sys

HOME_NAME = "MangaEditor"
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe")


def launcher_dir():
    return os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))


def data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, HOME_NAME)


def _same_file(first, second):
    try:
        with open(first, "rb") as a, open(second, "rb") as b:
            return a.read() == b.read()
    except OSError:
        return False


def needs_setup(app_dir, home):
    """First run, or an update whose requirements.txt differs from what was installed."""
    installed = os.path.join(home, "requirements.installed.txt")
    return not (
        os.path.isfile(os.path.join(home, "python", "python.exe"))
        and os.path.isfile(installed)
        and _same_file(os.path.join(app_dir, "requirements.txt"), installed)
    )


def setup_command(root, app_dir, home):
    return [
        POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(root, "bootstrap.ps1"),
        "-AppDir", app_dir, "-DataDir", home,
    ]


def start_command(root, app_dir, home):
    return [os.path.join(home, "python", "pythonw.exe"), os.path.join(app_dir, "run.py")]


def _hide_console():
    window = ctypes.windll.kernel32.GetConsoleWindow()
    if window:
        ctypes.windll.user32.ShowWindow(window, 0)


def _fail(message):
    print()
    print(message)
    input("Press Enter to close...")
    return 1


def main():
    root = launcher_dir()
    app_dir = os.path.join(root, "app")
    home = data_dir()
    if not os.path.isfile(os.path.join(app_dir, "run.py")):
        return _fail(f"The 'app' folder is missing next to MangaEditor.exe ({app_dir}). Extract the whole zip.")

    if needs_setup(app_dir, home):
        print("MangaEditor: first launch, downloading Python and the AI packages. This takes 10-20 minutes.")
        if subprocess.call(setup_command(root, app_dir, home)) != 0:
            return _fail("Setup failed. Check your internet connection and run MangaEditor.exe again.")
    else:
        _hide_console()

    environment = dict(os.environ, MANGA_EDITOR_HOME=home, MANGA_SKIP_CUDA_SETUP="1")
    subprocess.Popen(
        start_command(root, app_dir, home), cwd=root, env=environment, close_fds=True,
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 512),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
