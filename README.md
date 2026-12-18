# LAN Chat & File Sharing qua Socket (Python)

Đồ án Socket — Hoàng Văn Phong (MSSV 25120120) và Phúc.

Chat và gửi file ngang hàng trong mạng LAN, giao diện dòng lệnh. Dùng UDP broadcast để tìm người online, TCP để chat và truyền file.

## Cài đặt

Cần Windows 10/11 và Python 3.8 trở lên. Cài thư viện một lần:

```powershell
pip install -r requirements.txt
```

Lần chạy đầu, chọn **Allow access** khi Windows Firewall hỏi (tick cả mạng Private và Public).

## Chạy

Hai máy cùng mạng LAN/Wi-Fi:

```powershell
python lanchat.py --name Phúc      # máy 1
python lanchat.py --name Phong     # máy 2
```

Hai cửa sổ trên một máy:

```powershell
python lanchat.py --name Phúc  --port 5002 --bcast 127.255.255.255
python lanchat.py --name Phong --port 5001 --bcast 127.255.255.255
```

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `--name` | bắt buộc | Tên hiển thị |
| `--port` (hoặc `--tcp_port`) | 5000 | Cổng TCP lắng nghe |
| `--udp-port` (hoặc `--udp_port`) | 9999 | Cổng UDP discovery, mọi máy phải giống nhau |
| `--bcast` | 255.255.255.255 | Địa chỉ broadcast. Chỉ cần đặt khi chạy trên một máy, hoặc muốn giới hạn vào một mạng, ví dụ `192.168.1.255` |
| `--downloads` | `downloads` | Thư mục lưu file nhận được |

Các lệnh trong chương trình:

| Lệnh | Chức năng |
|---|---|
| `/list` | Danh sách người online |
| `/chat <tên\|số>` | Chọn người để chat |
| văn bản bất kỳ | Gửi tin nhắn |
| `/send <file>` | Gửi file cho người đang chat |
| `/leave` | Rời cuộc chat |
| `/status <online\|away>` | Đổi trạng thái |
| `/help`, `/quit` | Trợ giúp, thoát |

## Kiểm thử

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
