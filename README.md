# LAN Chat & File Sharing qua Socket (Python)

Đồ án Socket
- Hoàng Văn Phong (MSSV 25120120).
- Nguyễn Hữu Phúc (MSSV 25120125).

Chat và gửi file ngang hàng trong mạng LAN, giao diện dòng lệnh. Dùng UDP broadcast để tìm người online, TCP để chat và truyền file.

## 1. Cài đặt

Cần Windows 10/11 và Python 3.8 trở lên. Cài thư viện một lần:

```powershell
pip install -r requirements.txt
```

Lần chạy đầu, chọn **Allow access** khi Windows Firewall hỏi (tick cả mạng Private và Public).

## 2. Chạy

Hai máy cùng mạng LAN/Wi-Fi:

```powershell
python lanchat.py --name Phúc      # máy 1
python lanchat.py --name Phong     # máy 2
```

Hai cửa sổ trên một máy:

```powershell
python lanchat.py --name Phúc  --port 5002 
python lanchat.py --name Phong --port 5001 
```

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `--name` | bắt buộc | Tên hiển thị |
| `--tcp_port` | 5000 | Cổng TCP lắng nghe  |
| `--udp_port` | 9999 | Cổng UDP discovery, mọi máy phải giống nhau |
| `--bcast` | 255.255.255.255 | Địa chỉ broadcast |
| `--downloads` | `downloads` | Thư mục lưu file nhận được |

Các lệnh trong chương trình:

| Lệnh | Chức năng |
|---|---|
| `/list` | Danh sách người online |
| `/chat <tên\|số>` | Chọn người để chat |
| `văn_bản_bất_kỳ` | Gửi tin nhắn |
| `/send <file>` | Gửi file cho người đang chat |
| `/leave` | Rời cuộc chat |
| `/status <online\|away>` | Đổi trạng thái |
| `/help` | Trợ giúp |
| `/quit` | Thoát |

## 3. Kiểm thử

Test tự động:

```powershell
python -m unittest discover -s tests -v
```

Kiểm tra bằng tay:

1. Hai máy thấy nhau trong `/list`; đóng một cửa sổ, sau tối đa 10 giây máy kia báo offline.
2. Đang gõ dở thì bên kia gửi tin: chữ đang gõ vẫn còn.
3. Gửi file lớn (`python tests/make_samples.py --big`) và chat trong lúc gửi.
4. So sánh file gửi và nhận: `Get-FileHash <file gửi>, <file nhận>`.

Bài tập mốc 1: `tests/echo_server.py`, `tests/echo_client.py`, `tests/udp_test.py`.
