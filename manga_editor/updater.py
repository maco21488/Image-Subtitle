"""Finds a newer GitHub release and installs it over the portable Editor or the Reader exe (standard library only)."""
from .i18n import tr
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import Callable, NamedTuple, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .version import APP_VERSION

REPO = "maco21488/Image-Subtitle"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
EDITOR_ASSET_PREFIX = "MangaEditor-portable-"
READER_ASSET_PREFIX = "MangaReader-win64-"
LAUNCHER_FILES = ("bootstrap.ps1", "MangaEditor.bat", "README_run.txt")
_USER_AGENT = "MangaEditor-Updater"


class UpdateError(Exception):
    """A failure whose message can be shown to the user as is."""


class UpdateCancelled(UpdateError):
    pass


class Asset(NamedTuple):
    name: str
    url: str
    size: int


@dataclass
class ReleaseInfo:
    tag: str
    notes: str = ""
    page_url: str = RELEASES_URL
    assets: list = field(default_factory=list)

    @property
    def version(self):
        return self.tag.lstrip("vV")


def parse_version(text):
    match = re.match(r"\s*[vV]?(\d+(?:\.\d+)*)", str(text or ""))
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def is_newer(latest, current):
    first, second = parse_version(latest), parse_version(current)
    if not first or not second:
        return False
    width = max(len(first), len(second))
    return first + (0,) * (width - len(first)) > second + (0,) * (width - len(second))


def is_trusted_url(url):
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and (
        host == "github.com" or host.endswith(".github.com") or host.endswith(".githubusercontent.com")
    )


def parse_release(data):
    if not isinstance(data, dict) or not data.get("tag_name"):
        raise UpdateError(tr("Phản hồi từ GitHub không hợp lệ."))
    assets = [
        Asset(str(item.get("name", "")), str(item.get("browser_download_url", "")), int(item.get("size") or 0))
        for item in data.get("assets") or []
        if isinstance(item, dict)
    ]
    return ReleaseInfo(
        tag=str(data["tag_name"]),
        notes=str(data.get("body") or "").strip(),
        page_url=str(data.get("html_url") or RELEASES_URL),
        assets=assets,
    )


def fetch_latest_release(timeout=10, opener=urlopen):
    request = Request(LATEST_URL, headers={"Accept": "application/vnd.github+json", "User-Agent": _USER_AGENT})
    try:
        with opener(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code == 404:
            raise UpdateError(tr("Chưa có bản phát hành nào trên GitHub.")) from error
        raise UpdateError(tr("GitHub trả về lỗi {0}.").format(error.code)) from error
    except (URLError, OSError, ValueError) as error:
        raise UpdateError(tr("Không kết nối được tới GitHub. Hãy kiểm tra mạng.")) from error
    return parse_release(data)


def find_asset(release, prefix, suffix=".zip"):
    for asset in release.assets:
        if asset.name.startswith(prefix) and asset.name.lower().endswith(suffix) and is_trusted_url(asset.url):
            return asset
    return None


def download_asset(asset, dest_dir, progress: Optional[Callable] = None, cancelled: Optional[Callable] = None, opener=urlopen):
    """Download to `dest_dir`; `progress(done, total)` and `cancelled()` are polled once per chunk."""
    if not is_trusted_url(asset.url):
        raise UpdateError(tr("Địa chỉ tải về không đáng tin cậy."))
    target = os.path.join(dest_dir, os.path.basename(asset.name))
    partial = target + ".part"
    request = Request(asset.url, headers={"User-Agent": _USER_AGENT})
    try:
        with opener(request, timeout=30) as response, open(partial, "wb") as out:
            if not is_trusted_url(response.geturl()):
                raise UpdateError(tr("Địa chỉ tải về không đáng tin cậy."))
            total = int(response.headers.get("Content-Length") or asset.size or 0)
            done = 0
            while True:
                if cancelled and cancelled():
                    raise UpdateCancelled(tr("Đã hủy tải bản cập nhật."))
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if asset.size and os.path.getsize(partial) != asset.size:
            raise UpdateError(tr("File tải về bị thiếu dữ liệu. Hãy thử lại."))
        os.replace(partial, target)
    except UpdateError:
        _silent_remove(partial)
        raise
    except (URLError, OSError) as error:
        _silent_remove(partial)
        raise UpdateError(tr("Tải bản cập nhật thất bại. Hãy kiểm tra mạng rồi thử lại.")) from error
    return target


def _silent_remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def extract_zip(zip_path, dest):
    """Extract while refusing entries that would land outside `dest`."""
    root = os.path.realpath(dest)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for member in archive.infolist():
                target = os.path.realpath(os.path.join(root, member.filename))
                if os.path.commonpath([root, target]) != root:
                    raise UpdateError(tr("Gói cập nhật chứa đường dẫn không hợp lệ."))
            archive.extractall(root)
    except zipfile.BadZipFile as error:
        raise UpdateError(tr("Gói cập nhật bị hỏng.")) from error


# ── Portable Editor: app/ is replaced, the launcher exe stays (it is running) ─────────────────

def editor_app_dir():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def editor_launcher_path(app_dir=None):
    return os.path.join(os.path.dirname(app_dir or editor_app_dir()), "MangaEditor.exe")


def editor_install_supported(app_dir=None):
    app_dir = app_dir or editor_app_dir()
    return os.path.isfile(os.path.join(app_dir, "VERSION")) and os.path.isfile(editor_launcher_path(app_dir))


def _find_staged_root(staged):
    candidates = [staged] + [os.path.join(staged, name) for name in sorted(os.listdir(staged))]
    for base in candidates:
        if os.path.isfile(os.path.join(base, "app", "run.py")):
            return base
    raise UpdateError(tr("Gói cập nhật không đúng định dạng Editor."))


def install_editor_update(zip_path, app_dir=None):
    app_dir = os.path.abspath(app_dir or editor_app_dir())
    root = os.path.dirname(app_dir)
    with tempfile.TemporaryDirectory(prefix="mangaeditor_update_") as staged:
        extract_zip(zip_path, staged)
        base = _find_staged_root(staged)
        new_app = os.path.join(base, "app")
        package, new_package = os.path.join(app_dir, "manga_editor"), os.path.join(new_app, "manga_editor")
        stale = set(_py_files(package)) - set(_py_files(new_package))
        try:
            # VERSION goes last so an interrupted copy is retried on the next check.
            shutil.copytree(new_app, app_dir, dirs_exist_ok=True, ignore=shutil.ignore_patterns("VERSION", "__pycache__"))
            for name in stale:
                _silent_remove(os.path.join(package, name))
            shutil.rmtree(os.path.join(package, "__pycache__"), ignore_errors=True)
            for name in LAUNCHER_FILES:
                source = os.path.join(base, name)
                if os.path.isfile(source):
                    shutil.copy2(source, os.path.join(root, name))
            version_file = os.path.join(new_app, "VERSION")
            if os.path.isfile(version_file):
                shutil.copy2(version_file, os.path.join(app_dir, "VERSION"))
        except OSError as error:
            raise UpdateError(tr("Không ghi được bản cập nhật vào {0}: {1}").format(app_dir, error)) from error


def _py_files(folder):
    return [name for name in os.listdir(folder) if name.endswith(".py")] if os.path.isdir(folder) else []


# ── Reader exe: a running exe can be renamed but not overwritten ──────────────────────────────

def reader_install_supported():
    return bool(getattr(sys, "frozen", False)) and os.path.isfile(sys.executable)


def reader_exe_path():
    return os.path.abspath(sys.executable)


def cleanup_reader_leftovers(exe_path=None):
    exe_path = exe_path or reader_exe_path()
    for suffix in (".old", ".new"):
        _silent_remove(exe_path + suffix)


def install_reader_update(zip_path, exe_path=None):
    exe_path = os.path.abspath(exe_path or reader_exe_path())
    new_path, old_path = exe_path + ".new", exe_path + ".old"
    try:
        with zipfile.ZipFile(zip_path) as archive:
            member = next((m for m in archive.infolist() if os.path.basename(m.filename).lower() == "mangareader.exe"), None)
            if member is None:
                raise UpdateError(tr("Gói cập nhật không có MangaReader.exe."))
            with archive.open(member) as source, open(new_path, "wb") as out:
                shutil.copyfileobj(source, out)
    except zipfile.BadZipFile as error:
        raise UpdateError(tr("Gói cập nhật bị hỏng.")) from error
    except OSError as error:
        _silent_remove(new_path)
        raise UpdateError(tr("Không ghi được vào thư mục của ứng dụng: {0}").format(error)) from error
    except UpdateError:
        _silent_remove(new_path)
        raise
    with open(new_path, "rb") as file:
        header = file.read(2)
    if header != b"MZ":
        _silent_remove(new_path)
        raise UpdateError(tr("MangaReader.exe trong gói cập nhật không hợp lệ."))
    _silent_remove(old_path)
    try:
        os.replace(exe_path, old_path)
        try:
            os.replace(new_path, exe_path)
        except OSError:
            os.replace(old_path, exe_path)
            raise
    except OSError as error:
        _silent_remove(new_path)
        raise UpdateError(tr("Không thay được MangaReader.exe: {0}").format(error)) from error


# ── Restart ───────────────────────────────────────────────────────────────────────────────────

def relaunch(command, cwd=None):
    environment = dict(os.environ)
    # A onefile exe started from another onefile process would reuse its extraction folder, which is deleted on exit.
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = getattr(subprocess, "DETACHED_PROCESS", 8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 512)
    subprocess.Popen(command, cwd=cwd, env=environment, close_fds=True, creationflags=flags)


@dataclass
class UpdateTarget:
    name: str
    asset_prefix: str
    supported: Callable
    install: Callable
    relaunch_command: Callable


def editor_target():
    return UpdateTarget(
        "Editor", EDITOR_ASSET_PREFIX, editor_install_supported, install_editor_update,
        lambda: [editor_launcher_path()],
    )


def reader_target():
    return UpdateTarget(
        "Reader", READER_ASSET_PREFIX, reader_install_supported, install_reader_update,
        lambda: [reader_exe_path()],
    )


def current_version():
    return APP_VERSION
