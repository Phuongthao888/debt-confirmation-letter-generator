Xây dựng công cụ lập thư xác nhận công nợ hàng loạt theo danh sách khách hàng. 
Chỉ cần dùng đúng hạng mục tự đối chiếu cuối năm (đối tác gửi lại phòng kế toán)

- Nguồn data: sync từ SAP IMV, GHA, VHA, khi sync xong sẽ lưu ở sheet mà kế toán cung cấp. Trong google sheet sẽ có cột phân loại xem khách hàng nào là của IMV, GHA, VHA. Ví dụ IMV và GHA sync ra cùng 1 khách hàng, như vậy thì chúng ta ưu tiên để phân loại là thuộc GHA, vì IMV có chứa full danh sách khách hàng của cả 2 công ty lun.

- Về mặt giao diện: phần sidebar sẽ có có các menu, tạo file word như template (ở phía cuối tên mỗi file word có tên từng công ty), có tab quản lý danh sách khách hàng (cho phép khi sync ở trên app, nếu có xuất hiện khách hàng mới thì tự động cập nhật vào danh sách khách hàng trên sheet luôn nha)

- Về mặt chức năng tạo file để lưu về máy, vì là có 2 bản (tiếng việt và tiếng anh), nên ở table tick chọn những khách hàng cần tạo thư công nợ, thì ở bên cạnh cũng phải cho tick chọn là tạo bản tiếng anh hay tiếng việt nữa, phải có nút select all tiếng anh/ select all tiếng việt. Cần có phần logic, phải có phần quản lý role/user. 

Về section Đơn vị gửi thư thì không cần: nơi lập thư, người ký thư, chức vụ
Về section kỳ xác nhận và thời hạn thì các giá trị ở đây do end-user chọn. 
Về section nơi nhận thư phản hồi thì do bên end-user tự điền.
[ở các hạn mục section này tôi có gửi ảnh ở đoạn chat rồi] 

- Về phần nghiệp vụ deploy của IT: Tôi sẽ push lên git -> phần action chạy build thành desktop app -> tải desktop app về setup. Để cho đơn giản thì tôi sẽ để repo public. Nhưng về các file môi trường như .env/key sẽ là file nén do IT quản lý, thì khi cài về máy, IT phải cung cấp file zip này để nhập vào, thì khi đó end-user mới sử dụng được. 
Tôi muốn ở sidebar có phần quản lý phiên bản, chỉ cần tôi push code lên git, thì khi login bằng tài khoản của admin vào tol được setup trên máy thì sẽ có butt 'tải phiên bản thử nghiêm' tôi dùng thấy ok thì phát hành bản đó. Thì khi tôi bấm phát hàng thì ở máy của end-user sẽ thấy nút cập nhật. (Tôi cần việc tự động như vậy thay vì phải tự cài lại từ đầu). 