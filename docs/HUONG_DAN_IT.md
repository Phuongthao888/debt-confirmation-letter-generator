# Hướng dẫn cho IT

## 1. Chuẩn bị (một lần)

1. **Google**: tạo Service Account trên Google Cloud, bật Google Sheets API, tải khoá JSON về, đặt tên `service_account.json` cạnh `.env`.
2. **Hai Google Sheet**, đều chia sẻ quyền Editor cho email của Service Account:
   - Sheet danh sách khách hàng của kế toán (`GOOGLE_SHEET_ID`).
   - Một file trống riêng của IT (`GOOGLE_SYSTEM_SHEET_ID`): app lưu người dùng và lịch sử thư. Không chia sẻ cho ai khác, vì ai sửa được file này thì tự cấp quyền được.
3. Chép `.env.example` thành `.env` rồi điền. `.env`, khoá JSON và file `.zip` đã nằm trong `.gitignore`.
4. **SAP**: tài khoản cần đọc được BusinessPartners, và tạo / chạy được SQLQueries. Lần đồng bộ đầu tiên, app tạo trên SAP của mỗi công ty một truy vấn chỉ đọc tên `IMV_DebtLetter_Balance`.

Chạy thử từ mã nguồn: `pip install -r requirements.txt`, rồi `python desktop.py`. Đăng nhập bằng `ADMIN_USERNAME` / `ADMIN_PASSWORD`; app bắt đổi mật khẩu ngay.

Xem giao diện bằng dữ liệu giả, không cần SAP hay Google: `python -m tests.demo`.

## 2. File cấu hình cho máy người dùng

- `python tools/pack_config.py`: tạo `dist/cau-hinh-nguoi-dung.zip` (không có tài khoản quản trị).
- `python tools/pack_config.py --admin`: bản cho máy IT.

File có mật khẩu (AES). Gửi mật khẩu bằng kênh khác với file. Sau khi nhập, app mã hoá cấu hình theo tài khoản Windows của máy đó.

Máy người dùng vẫn phải giữ mật khẩu SAP và khoá Google để app chạy, nên người rành kỹ thuật dùng chính máy đó vẫn có thể lấy ra được. Hãy dùng tài khoản SAP ít quyền nhất có thể.

## 3. Build và phát hành

1. Repo > Settings > Actions > General > Workflow permissions: chọn **Read and write permissions**.
2. Push lên `main`. Workflow *Build bản thử nghiệm* chạy test, build bộ cài, đưa lên GitHub Releases dạng Pre-release. Chỉ sửa file `.md` thì không build.
3. Lần đầu: tải `ThuCongNo-Setup-x.y.z.exe` ở trang Releases về cài. Windows SmartScreen có thể cảnh báo vì bộ cài chưa ký số: More info > Run anyway.
4. Các lần sau: đăng nhập quản trị > **Phiên bản** > **Tải phiên bản thử nghiệm** > dùng thử > **Phát hành**. Máy người dùng hiện nút **Cập nhật** khi đăng nhập, hoặc trong vòng 2 giờ nếu app đang mở.

Nút Phát hành cần token: GitHub > Settings > Developer settings > Fine-grained tokens, chỉ chọn repo này, quyền **Actions: Read and write**. Dán vào menu Phiên bản; token chỉ lưu trên máy đó.

Số phiên bản = hai số đầu trong file `VERSION` + số lần chạy workflow.

## 4. Quy tắc dữ liệu

- **Phân loại**: kế toán quyết định trên cột Phân loại, app không ghi đè. Khách chưa phân loại mặc định là IMV; khách không có ở IMV thì thuộc công ty có khách đó. Số dư lấy từ đúng công ty ghi trong cột này. Đổi phân loại xong phải đồng bộ lại mới tạo được thư. Công ty khác cũng còn số dư thì app ghi chú trên dòng đó.
- **Khách mới**: chỉ thêm vào sheet khi có số dư ở ít nhất một công ty.
- **Số dư**: tổng Nợ trừ Có của bút toán có ngày hạch toán đến hết ngày chốt, theo nguyên tệ VND / USD / EUR.
- **Liên hệ của đơn vị gửi thư**: lấy từ Company Details trên SAP mỗi lần đồng bộ, lưu ở tab `LienHeCongTy` trong sheet của IT. SAP để trống thì IT điền tay vào tab này, app không ghi đè.
- **Ghi vào sheet**: app tìm cột theo tiêu đề (cần có cột "Mã khách hàng" hoặc "Mã KH"), thiếu cột nào thì thêm vào cuối, không đụng cột khác. Số dư luôn cập nhật; phân loại, tên, địa chỉ, liên hệ chỉ điền khi ô trống.
- **Một công ty SAP lỗi** thì cả lần đồng bộ dừng và không ghi gì, để không lẫn số dư cũ và mới.
- **Không tạo thư** khi số dư âm, hoặc số dư chưa đồng bộ đúng ngày chốt đang chọn.
- **Số thư** chạy riêng theo công ty và năm chốt. Tạo lại cho cùng khách, cùng ngày chốt thì giữ số cũ. Hai máy bấm tạo thư đúng cùng lúc có thể bị trùng số.
- **Mẫu Word**: 6 file `.docx` ở thư mục gốc. Sửa câu chữ được, nhưng giữ nguyên tên file, các dòng tiêu đề và bảng; push lên là vào bản mới. Test sẽ báo nếu mẫu bị lệch cấu trúc.

## 5. Sự cố

Nhật ký: `%APPDATA%\DebtLetter\logs\app.log`.
