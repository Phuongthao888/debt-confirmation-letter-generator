"""Cập nhật app và phát hành phiên bản qua GitHub Releases của repo (công khai).

- Push lên main -> release.yml build bộ cài, tạo Pre-release kèm release.json = bản THỬ NGHIỆM, chỉ admin thấy.
- Admin cài thử rồi bấm "Phát hành" -> gọi promote.yml -> thành bản chính thức (latest) -> mọi máy thấy nút "Cập nhật".
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import threading
import time

import requests

from app.config import data_dir, load_secret, save_secret, settings
from app.version import APP_VERSION, is_newer, parse_version

REPO = "Phuongthao888/debt-confirmation-letter-generator"
ASSET = "ThuCongNo-Setup-{}.exe"
TOKEN_FILE = "release_token.dat"
CACHE_SECONDS = 600

state = {"state": "idle", "progress": 0, "message": "", "version": ""}
_lock = threading.Lock()
_cache: dict = {}
quit_app = None  # desktop.py gán: hàm đóng cửa sổ sau khi chạy bộ cài


class UpdateError(RuntimeError):
    pass


def token() -> str:
    return load_secret(TOKEN_FILE) or settings.get("GITHUB_RELEASE_TOKEN")


def save_token(value: str) -> None:
    value = value.strip()
    if value and not value.startswith(("github_pat_", "ghp_")):
        raise UpdateError("Token GitHub phải bắt đầu bằng github_pat_ hoặc ghp_")
    save_secret(TOKEN_FILE, value)


def _headers() -> dict:
    out = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token():
        out["Authorization"] = f"Bearer {token()}"
    return out


def _manifest(url: str) -> dict | None:
    res = requests.get(url, timeout=10, headers={"Cache-Control": "no-cache"})
    if res.status_code == 404:
        return None  # chưa phát hành bản nào
    res.raise_for_status()
    data = res.json()
    version = str(data.get("version", ""))
    if parse_version(version) == (0, 0, 0) or not data.get("sha256"):
        raise UpdateError("Thông tin phiên bản trên GitHub không hợp lệ")
    # Chỉ tải bộ cài từ đúng repo này, không dùng địa chỉ ghi trong file
    data["url"] = f"https://github.com/{REPO}/releases/download/v{version}/{ASSET.format(version)}"
    return data


def _cached(name: str, load, force: bool):
    with _lock:
        hit = _cache.get(name)
    if hit and not force and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        value = load()
    except (requests.exceptions.RequestException, ValueError) as exc:
        raise UpdateError("Không kiểm tra được phiên bản mới. Kiểm tra mạng Internet rồi thử lại.") from exc
    with _lock:
        _cache[name] = (time.time(), value)
    return value


def stable(force: bool = False) -> dict | None:
    # Link này không tính vào giới hạn 60 lần/giờ của GitHub API (cả văn phòng dùng chung 1 IP)
    return _cached("stable", lambda: _manifest(f"https://github.com/{REPO}/releases/latest/download/release.json"), force)


def _load_beta() -> dict | None:
    res = requests.get(f"https://api.github.com/repos/{REPO}/releases", params={"per_page": 20}, headers=_headers(), timeout=10)
    if res.status_code in (401, 403, 429):
        raise UpdateError("GitHub từ chối: token phát hành sai / hết hạn, hoặc đã hỏi quá nhiều lần. Thử lại sau ít phút.")
    res.raise_for_status()
    found = [r for r in res.json() if r.get("prerelease") and not r.get("draft")]
    if not found:
        return None
    newest = max(found, key=lambda r: parse_version(r["tag_name"]))
    return _manifest(f"https://github.com/{REPO}/releases/download/{newest['tag_name']}/release.json")


def beta(force: bool = False) -> dict | None:
    """Bản thử nghiệm mới nhất, nếu mới hơn bản chính thức."""
    current, found = stable(force), _cached("beta", _load_beta, force)
    return found if found and (not current or is_newer(found["version"], current["version"])) else None


def _public(info: dict | None) -> dict | None:
    return info and {k: info.get(k, "") for k in ("version", "notes", "published_at")}


def info(admin: bool, force: bool = False) -> dict:
    current = stable(force)
    out = {"current": APP_VERSION, "desktop": bool(getattr(sys, "frozen", False)), "stable": _public(current),
           "update": bool(current and is_newer(current["version"], APP_VERSION))}
    if admin:
        test = beta(force)
        out.update(beta=_public(test), beta_update=bool(test and is_newer(test["version"], APP_VERSION)),
                   can_promote=bool(test and parse_version(test["version"]) == parse_version(APP_VERSION)),
                   has_token=bool(token()))
    return out


def _download(url: str, dest, sha256: str) -> None:
    digest, done = hashlib.sha256(), 0
    part = dest.with_suffix(".part")
    with requests.get(url, stream=True, timeout=60) as res, open(part, "wb") as out:
        res.raise_for_status()
        total = int(res.headers.get("Content-Length") or 0)
        for chunk in res.iter_content(256 * 1024):
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if total:
                state["progress"] = min(99, done * 100 // total)
    if digest.hexdigest() != sha256.lower():
        part.unlink()
        raise UpdateError("File tải về không khớp mã kiểm tra, đã huỷ cập nhật. Phiên bản đang dùng giữ nguyên.")
    os.replace(part, dest)


def _install(release: dict) -> None:
    try:
        folder = data_dir() / "updates"
        folder.mkdir(exist_ok=True)
        for old in folder.iterdir():
            old.unlink()
        dest = folder / ASSET.format(release["version"])
        _download(release["url"], dest, release["sha256"])
        state.update(state="installing", progress=100, message="Đang cài đặt. App sẽ tự đóng rồi mở lại.")
        subprocess.Popen([str(dest), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/RELAUNCH"],
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True)
        time.sleep(1.5)
        if quit_app:
            quit_app()
    except UpdateError as exc:
        state.update(state="error", message=str(exc))
    except (OSError, requests.exceptions.RequestException):
        state.update(state="error", message="Không tải được bản cập nhật. Kiểm tra mạng Internet rồi thử lại.")


def start(channel: str) -> str:
    if not getattr(sys, "frozen", False):
        raise UpdateError("Chỉ cập nhật được trong app đã cài đặt")
    release = beta(True) if channel == "beta" else stable(True)
    if not release or not is_newer(release["version"], APP_VERSION):
        raise UpdateError("Bạn đang dùng phiên bản mới nhất")
    with _lock:
        if state["state"] in ("downloading", "installing"):
            raise UpdateError("Đang cập nhật, vui lòng chờ")
        state.update(state="downloading", progress=0, message="Đang tải bản cập nhật", version=release["version"])
    threading.Thread(target=_install, args=(release,), daemon=True).start()
    return release["version"]


def promote(version: str) -> None:
    """Chỉ phát hành đúng bản admin đang chạy thử."""
    test = beta(True)
    if not test or version != test["version"] or parse_version(version) != parse_version(APP_VERSION):
        raise UpdateError("Chỉ phát hành được bản thử nghiệm mới nhất mà máy này đang chạy")
    if not token():
        raise UpdateError("Chưa có token phát hành")
    try:
        res = requests.post(f"https://api.github.com/repos/{REPO}/actions/workflows/promote.yml/dispatches",
                            headers=_headers(), json={"ref": "main", "inputs": {"version": version}}, timeout=15)
    except requests.exceptions.RequestException:
        raise UpdateError("Không kết nối được GitHub") from None
    if res.status_code >= 300:
        raise UpdateError({401: "Token sai hoặc đã hết hạn", 403: "Token cần quyền Actions: Read and write trên repo này",
                           404: "Không thấy promote.yml, hoặc token không có quyền trên repo này"}.get(
            res.status_code, f"GitHub báo lỗi {res.status_code}"))
    with _lock:
        _cache.clear()
