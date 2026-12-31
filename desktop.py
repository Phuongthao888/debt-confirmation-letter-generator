"""Điểm vào app desktop: cửa sổ riêng (Microsoft Edge WebView2) + máy chủ Flask nội bộ trên cổng ngẫu nhiên.

Chạy khi phát triển: python desktop.py. Tự kiểm tra bản build: DebtLetter.exe --self-test
"""
import ctypes
import logging
import logging.handlers
import os
import sys
import threading
import webbrowser

TITLE = "Thư xác nhận công nợ"
LOADING = """<!DOCTYPE html><meta charset="utf-8"><body style="margin:0;height:100vh;display:grid;place-items:center;
background:#f6f2ea;color:#0f3a32;font:18px 'Segoe UI',sans-serif">Đang mở app</body>"""


def message(text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x40 | 0x40000)


def setup_logging(folder) -> None:
    (folder / "logs").mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(folder / "logs" / "app.log", maxBytes=1_000_000, backupCount=3,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    logging.getLogger("werkzeug").setLevel(logging.WARNING)


def start_server():
    import truststore
    truststore.inject_into_ssl()  # dùng chứng chỉ của Windows (máy có diệt virus / tường lửa công ty)
    from werkzeug.serving import make_server

    from app import config
    from app.server import app
    config.settings.reload()
    app.secret_key = config.session_key()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if config.settings.ready:
        threading.Thread(target=_warm_up, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/"


def _warm_up() -> None:
    """Kết nối Google trong lúc người dùng gõ mật khẩu, để đăng nhập xong là có danh sách ngay."""
    from app import sheets, store
    try:
        store.users()
        sheets.customer_sheet().tabs()
    except Exception as exc:  # màn hình đăng nhập sẽ báo lỗi cụ thể
        logging.getLogger("debtletter").warning("Chưa kết nối được Google Sheets: %s", exc)


def self_test() -> None:
    """Kiểm tra bản đã đóng gói đủ thư viện, giao diện và cả 6 file mẫu (GitHub Actions chạy sau khi build)."""
    import requests
    import webview  # noqa: F401
    from datetime import date

    from app import letters
    url = start_server()
    assert requests.get(url, timeout=10).status_code == 200
    assert requests.get(url + "web/app.js", timeout=10).status_code == 200
    assert requests.get(url + "api/me", timeout=10).json()["app"] == "DebtLetter"
    day = date(2026, 12, 31)
    for company in letters.COMPANY_SUFFIX:
        for lang in letters.LANGS:
            letters.build(letters.Letter(company, lang, "001/2026/TXN", day, day, date(2027, 1, 15), "Test"))


class JsApi:
    def choose_folder(self, current=""):
        import webview
        start = current if current and os.path.isdir(current) else os.path.expanduser("~")
        picked = webview.windows[0].create_file_dialog(webview.FileDialog.FOLDER, directory=start)
        return picked[0] if picked else None


def main() -> None:
    from app.config import data_dir
    folder = data_dir()
    setup_logging(folder)
    log = logging.getLogger("debtletter")
    if "--self-test" in sys.argv:
        try:
            self_test()
        except BaseException:
            log.exception("Tự kiểm tra không đạt")
            os._exit(1)
        os._exit(0)

    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\DebtLetter")
    if ctypes.windll.kernel32.GetLastError() == 183:
        return message("App đang mở rồi. Hãy tìm cửa sổ app trên thanh Taskbar.")

    import webview

    from app import updater
    window = webview.create_window(TITLE, html=LOADING, js_api=JsApi(), width=1400, height=900, min_size=(1024, 680),
                                   maximized=True, text_select=True, background_color="#F6F2EA")

    def boot():
        try:
            url = start_server()
            updater.quit_app = window.destroy
            window.load_url(url)
        except Exception:
            log.exception("Không khởi động được")
            message(f"Không mở được app. Gửi file này cho IT:\n{folder / 'logs' / 'app.log'}")
            window.destroy()

    def closing():
        from app import server
        if server.busy():
            return window.create_confirmation_dialog("Đang xử lý", "App đang đồng bộ hoặc tạo thư. Vẫn đóng app?")

    window.events.closing += closing
    try:
        webview.start(boot, gui="edgechromium", private_mode=True)
    except Exception:
        log.exception("Không mở được cửa sổ app")
        message("Máy thiếu Microsoft Edge WebView2 Runtime. Hãy nhờ IT cài đặt rồi mở lại app.")
        webbrowser.open("https://developer.microsoft.com/microsoft-edge/webview2/")
    os._exit(0)


if __name__ == "__main__":
    main()
