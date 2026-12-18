# Kịch bản demo LAN Chat & File Sharing

Thời lượng khoảng 10 phút. **Máy A** do Phúc điều khiển, **máy B** do Phong điều khiển.

Ký hiệu: **A>** / **B>** là gõ trong chương trình, **Thấy** là kết quả cần chỉ cho người xem, **Nói** là lời thuyết minh.

## 0. Chuẩn bị (làm trước giờ demo)

- [ ] Python 3.8+ trên cả hai máy, mã nguồn giống nhau (`git pull`).
- [ ] Hai máy cùng một Wi-Fi/LAN. Wi-Fi trường thường chặn máy nói chuyện với nhau, nên chuẩn bị sẵn hotspot điện thoại.
- [ ] Đã chọn **Allow access** khi Windows Firewall hỏi (chạy thử một lần trước).
- [ ] Tạo file mẫu trên máy A: `python tests/make_samples.py --huge` (tạo thêm file 100 MB và 1 GB, cần khoảng 1,2 GB trống; máy B cần thêm 1 GB để nhận).
- [ ] Xóa thư mục `downloads\phong` cũ trên máy B để tên file không bị thêm `(1)`.
- [ ] Phóng to chữ terminal. Mở sẵn Wireshark nếu trình bày phần gói tin.
- [ ] Chạy `python -m unittest discover -s tests -v`, tất cả phải `OK`.

Mở terminal tại thư mục dự án.

**Phương án 2 máy:**

```powershell
python lanchat.py --name Phúc  --port 5002 --downloads downloads\phuc    # máy A
python lanchat.py --name Phong --port 5001 --downloads downloads\phong   # máy B
```

**Phương án dự phòng 1 máy** (mạng hỏng): mở hai cửa sổ, thêm `--bcast 127.255.255.255` vào cả hai lệnh trên.

Nếu hai máy không thấy nhau: thêm `--bcast` bằng địa chỉ broadcast của mạng (ví dụ `192.168.1.255`, xem IP bằng `ipconfig`).

## 1. Giới thiệu (1 phút)

**Nói:**
- Chat và gửi file ngang hàng trong LAN, không có server trung tâm: mỗi máy vừa là client vừa là server.
- Chỉ dùng thư viện chuẩn của Python.
- UDP broadcast để tìm nhau, TCP để chat và truyền file.
- UDP hợp với việc thông báo cho cả mạng, mất một gói thì 3 giây sau có gói khác. Tin nhắn và file không được mất hay sai thứ tự nên dùng TCP.

## 2. Tự tìm nhau bằng UDP (1,5 phút)

Khởi động máy A trước, rồi máy B.

**Thấy:** máy A hiện `[*] Phong is online`, máy B hiện `[*] Phúc is online`. Không ai phải nhập IP.

**A>** `/list`

**Thấy:** `1. Phong  (<IP>:5001)  online`

**A>** `/status away`

**Thấy:** máy B hiện ngay `[*] Phúc is now away`.

**A>** `/status online`

**Nói:** mỗi 3 giây mỗi máy phát `HELLO|tên|cổng TCP|trạng thái` tới toàn mạng qua cổng UDP 9999. Im lặng quá 10 giây thì bị coi là offline. Đổi trạng thái thì phát ngay, không chờ hết chu kỳ.

## 3. Chat qua TCP (2 phút)

**A>** `/chat Phong`

**Thấy:** máy A hiện `[*] Connected to Phong (...)`. Máy B chưa hiện gì, vì kết nối chat chỉ được nhận ra khi có tin đầu tiên.

**A>** `Chào Phong, nghe rõ không?`

**Thấy:** máy B hiện `[*] New message from Phúc (1 unread)`.

**B>** `/list` (thấy `[1 unread]`), rồi `/chat 1`

**Thấy:** `Switched to Phúc — 1 unread:` kèm tin nhắn.

**B>** `Rõ nhé, tiếng Việt có dấu 👍`

**Giữ chữ đang gõ:** B gõ `mình đang gõ dở` nhưng **chưa Enter**, A gửi một tin.

**Thấy:** tin của A hiện phía trên, chữ B đang gõ vẫn còn nguyên. B nhấn Enter.

**Nói:** TCP là dòng byte, không có ranh giới giữa các tin. Mỗi frame gồm header kết thúc bằng `\n` ghi số byte, sau đó là đúng số byte đó: `MSG|<length>|<tên>|<cổng>`. Bên nhận đọc đủ số byte nên không bị dính hay vỡ tin. `length` tính theo byte UTF-8, không theo ký tự.

## 4. Truyền file (3 phút)

Giữ nguyên cuộc chat, A đang chat với Phong.

**File tên tiếng Việt**

**A>** `/send tests/sample_files/Báo cáo cuối kỳ.txt`

**Thấy:** A hiện tiến trình và `Done`; B hiện `Received ... -> downloads\phong\Báo cáo cuối kỳ.txt`.

**Trùng tên:** A gửi lại đúng lệnh trên. B lưu thành `Báo cáo cuối kỳ(1).txt`, không ghi đè.

**File rỗng**

**A>** `/send tests/sample_files/empty.txt`

**Thấy:** nhận được file 0 byte, chương trình không bị treo.

**Vừa gửi file lớn vừa chat**

**A>** `/send tests/sample_files/1GB.bin`

Trong lúc phần trăm đang chạy, A và B nhắn qua lại.

**Thấy:** tin nhắn vẫn tới ngay.

**Nói:** mỗi lượt gửi file chạy trên một luồng và một kết nối TCP riêng, đọc từng khối 64 KB nên không nạp cả file vào RAM.

**Kiểm tra file nguyên vẹn** (đợi gửi xong):

```powershell
Get-FileHash tests\sample_files\1GB.bin    # máy A
Get-FileHash downloads\phong\1GB.bin       # máy B
```

**Thấy:** hai mã SHA256 giống hệt nhau.

**Nói:** `Done` ở bên gửi nghĩa là đã gửi hết dữ liệu, bên nhận không gửi xác nhận. Đây là giới hạn hiện tại.

## 5. Xử lý lỗi (2 phút)

| Thao tác | Kết quả cần thấy |
|---|---|
| **A>** `/send khong-co.txt` | `[!] File not found: khong-co.txt` |
| **A>** `/leave` | B hiện `Phúc left the chat — back to main prompt` |
| **A>** `/chat Phong`, gõ `lại đây`, rồi `/send tests/sample_files/1GB.bin`; đến khoảng 30% thì **đóng hẳn cửa sổ máy A** | B hiện `Receiving 1GB.bin ... failed ... — partial file deleted` |
| Đợi tối đa 10 giây | B hiện `[*] Phúc is offline` |
| **B>** `/list` | `No peers online yet` |

**Nói:** một kết nối lỗi không làm sập chương trình. File nhận dở bị xóa để không ai tưởng nhầm là file đầy đủ.

Mở lại chương trình trên máy A, B thấy `Phúc is online` trở lại. Sau đó hai bên `/quit`.

## 6. Wireshark (nếu được yêu cầu)

Chạy lại hai máy, bắt gói trên card mạng đang dùng (demo 1 máy thì chọn **Adapter for loopback traffic capture**).

| Bộ lọc | Chỉ cho người xem |
|---|---|
| `udp.port == 9999` | Gói `HELLO` gửi tới địa chỉ broadcast mỗi 3 giây |
| `tcp.port == 5001 \|\| tcp.port == 5002` | SYN, SYN-ACK, ACK khi `/chat`; header `MSG` đọc được bằng Follow TCP Stream |

Không bắt được trực tiếp thì mở ảnh trong [docs/wireshark/](docs/wireshark/).

## 7. Câu hỏi thường gặp

| Câu hỏi | Trả lời ngắn | Mã nguồn |
|---|---|---|
| Xử lý dính gói, vỡ gói thế nào? | Đọc header từng byte tới `\n` (không đọc lấn sang payload), rồi lặp `recv()` đến đủ `length` | [protocol.py](lanchat/protocol.py) |
| Sao không bị chặn khi vừa nghe vừa gõ? | Mỗi việc một luồng: phát UDP, nghe UDP, accept, mỗi kết nối, mỗi file | [tcp_server.py](lanchat/tcp_server.py) |
| Tránh tranh chấp dữ liệu giữa các luồng? | `Lock` cho bảng peer, chat và màn hình; mỗi socket chat có `send_lock` | [chat.py](lanchat/chat.py), [discovery.py](lanchat/discovery.py) |
| Gửi file tên `..\..\x.exe` thì sao? | Chỉ giữ phần tên cuối, thay ký tự cấm, tránh tên dành riêng của Windows | [file_transfer.py](lanchat/file_transfer.py) |
| Có mã hóa, xác thực không? | Không. Dữ liệu đi dạng rõ, ai trong LAN cũng có thể giả tên. Chỉ dùng trong mạng tin cậy | |
| Muốn an toàn hơn thì làm gì? | Bọc TCP bằng TLS (`ssl`), hỏi người nhận trước khi nhận file, gửi xác nhận kèm mã băm | |
