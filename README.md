# LAN Chat & File Sharing qua Socket (Python)

Đồ án Socket — Hoàng Văn Phong (MSSV 25120120) và Phúc.

Chat và gửi file ngang hàng trong mạng LAN, giao diện dòng lệnh. Chỉ dùng thư viện chuẩn của Python, không cần `pip install`.

- **UDP broadcast**: tự tìm người đang online và trạng thái `online` / `away`.
- **TCP**: chat và truyền file.

## Cài đặt và chạy

Cần Windows 10/11 và Python 3.8 trở lên. Lần chạy đầu, chọn **Allow access** khi Windows Firewall hỏi.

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
| `--port` | 5000 | Cổng TCP lắng nghe |
| `--udp-port` | 9999 | Cổng UDP discovery, mọi máy phải giống nhau |
| `--bcast` | 255.255.255.255 | Địa chỉ broadcast (nếu router chặn, dùng dạng `192.168.1.255`) |
| `--downloads` | `downloads` | Thư mục lưu file nhận được |

## Lệnh

| Lệnh | Chức năng |
|---|---|
| `/list` | Danh sách người online |
| `/chat <tên\|số>` | Chọn người để chat |
| văn bản bất kỳ | Gửi tin nhắn |
| `/send <file>` | Gửi file cho người đang chat |
| `/leave` | Rời cuộc chat |
| `/status <online\|away>` | Đổi trạng thái |
| `/help`, `/quit` | Trợ giúp, thoát |

## Giao thức

**UDP**: mỗi datagram là một dòng văn bản.

```text
HELLO|<name>|<tcp_port>|<status>     gửi mỗi 3 giây; im lặng quá 10 giây = offline
LEAVE|<name>|<tcp_port>              gửi khi thoát
```

**TCP**: header kết thúc bằng `\n`, sau đó là đúng số byte ghi trong header.

```text
MSG|<length>|<name>|<tcp_port>\n<nội dung UTF-8>
FILE|<size>|<filename>|<name>\n<nội dung file>
BYE|0\n
```

TCP là dòng byte không có ranh giới, nên bên nhận đọc đến `\n` để lấy header, rồi lặp `recv()` cho đến khi đủ số byte. Cách này xử lý được cả dính gói và vỡ gói. `length` tính theo byte UTF-8, không theo số ký tự.

Frame đầu tiên của một kết nối cho biết loại kết nối: `MSG` là chat (dùng cả hai chiều), `FILE` là truyền file (mỗi file một kết nối riêng). Vì vậy người nhận chỉ biết có kết nối chat khi tin đầu tiên tới.

## Mô hình luồng

| Luồng | Nhiệm vụ |
|---|---|
| Main | Đọc bàn phím, chạy lệnh, gửi tin |
| UDP broadcaster | Gửi `HELLO` mỗi 3 giây |
| UDP listener | Cập nhật danh sách peer, loại peer quá hạn |
| TCP acceptor | `accept()` và tạo luồng receiver |
| TCP receiver (mỗi kết nối) | Hiển thị tin hoặc lưu file |
| File sender (mỗi lượt gửi) | Gửi file mà không chặn chat |

Dữ liệu dùng chung (bảng peer, lịch sử, tin chưa đọc, kết nối) và việc in ra màn hình đều có `Lock`. Mỗi socket chat có `send_lock` riêng.

## Cấu trúc mã nguồn

```text
lanchat.py               điểm khởi chạy
lanchat/
  app.py                 ghép các thành phần, tham số dòng lệnh
  config.py              hằng số
  protocol.py            đóng gói / giải gói frame TCP và UDP
  peers.py               bảng peer
  discovery.py           UDP broadcaster và listener
  tcp_server.py          TCP acceptor và receiver
  chat.py                kết nối chat, tin chưa đọc
  file_transfer.py       gửi và nhận file
  console.py             giữ nguyên dòng đang gõ khi tin đến
  commands.py            các lệnh /...
tests/                   echo TCP, thử UDP, unit test
docs/wireshark/          ảnh UDP broadcast và TCP three-way handshake
```

## Xử lý lỗi

- Peer tắt đột ngột: báo `Connection to ... lost` và quay về prompt.
- Kết nối tới người đã offline: báo lỗi sau tối đa 5 giây.
- File đang nhận bị ngắt: xóa file dở.
- File trùng tên: lưu thành `a(1).txt`.
- Frame sai định dạng: đóng kết nối đó, các kết nối khác không bị ảnh hưởng.

Giới hạn: bên nhận không gửi xác nhận, nên `Done` ở bên gửi nghĩa là đã gửi hết dữ liệu, chưa chắc bên kia đã lưu được (ví dụ ổ đĩa đầy).

## Kiểm thử

```powershell
python -m unittest discover -s tests -v
```

Kiểm tra tay khi demo:

1. Hai máy thấy nhau trong `/list`; đóng một cửa sổ, sau tối đa 10 giây máy kia báo offline.
2. Đang gõ dở thì bên kia gửi tin: chữ đang gõ vẫn còn.
3. Gửi file lớn (`python tests/make_samples.py --big`) và chat trong lúc gửi.
4. So sánh file: `Get-FileHash <file gửi>, <file nhận>`.

Bài tập mốc 1: `tests/echo_server.py`, `tests/echo_client.py`, `tests/udp_test.py`.
