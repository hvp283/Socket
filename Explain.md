# Giải thích từng hàm trong dự án LAN Chat

Phạm vi: [lanchat.py](lanchat.py), thư mục [lanchat/](lanchat/), [tests/](tests/), `docs/` và `downloads/`.

Quy ước: tên bắt đầu bằng `_` là hàm dùng nội bộ. Số dòng đúng theo code ngày 13/12/2026.

## Luồng chạy chung

1. `lanchat.py` đọc tham số dòng lệnh và tạo `App`.
2. `App.start()` mở cổng TCP, rồi mở UDP để tìm nhau.
3. Vòng lặp bàn phím đưa mỗi dòng gõ cho `CommandHandler`.
4. Các module mạng gửi, nhận và in ra màn hình qua `ui.show_message()`.

---

## 1. lanchat.py

| Hàm | Làm gì |
|---|---|
| [`main`](lanchat.py#L7) | Điểm bắt đầu. Đọc tham số, tạo `App` với giao diện console, chạy vòng lặp bàn phím, và luôn gọi `shutdown()` khi thoát. Trả mã 1 nếu không mở được cổng |

## 2. lanchat/protocol.py: đóng gói và giải gói

| Hàm | Làm gì |
|---|---|
| [`_check_field`](lanchat/protocol.py#L21) | Cấm ký tự `\|` và xuống dòng trong một trường, vì chúng làm vỡ header |
| [`build_header`](lanchat/protocol.py#L28) | Tạo `CMD\|length\|args\n`; kiểm tra lệnh hợp lệ, độ dài không âm, header không quá 512 byte |
| [`encode_frame`](lanchat/protocol.py#L41) | Ghép header với payload thành một frame; chuỗi được đổi sang UTF-8 để `length` tính đúng số byte |
| [`FrameReader.__init__`](lanchat/protocol.py#L48) | Gắn với một socket và tạo bộ đệm riêng |
| [`FrameReader._fill`](lanchat/protocol.py#L52) | `recv()` thêm vào bộ đệm; trả `False` nếu bên kia đã đóng |
| [`FrameReader.read_header`](lanchat/protocol.py#L59) | Đọc đến `\n`, tách lệnh, độ dài, tham số. Dữ liệu dư được giữ cho frame sau, nên xử lý được dính gói |
| [`FrameReader.recv_exact`](lanchat/protocol.py#L91) | Lặp `recv()` đến khi đủ đúng n byte, nên xử lý được vỡ gói |
| [`FrameReader.iter_payload`](lanchat/protocol.py#L101) | Trả payload theo từng khối, để file lớn không nằm hết trong RAM |
| [`FrameReader.read_frame`](lanchat/protocol.py#L118) | Đọc một frame trọn vẹn. Riêng `FILE` chỉ đọc header, phần nội dung đọc bằng `iter_payload` |
| [`parse_sender`](lanchat/protocol.py#L132) | Lấy tên và cổng người gửi từ header `MSG`, sai thì ném `ProtocolError` |
| [`build_hello`](lanchat/protocol.py#L141) | Tạo gói UDP `HELLO` (tôi đang online) |
| [`build_leave`](lanchat/protocol.py#L147) | Tạo gói UDP `LEAVE` (tôi thoát) |
| [`parse_udp`](lanchat/protocol.py#L151) | Giải mã gói UDP thành dict; sai định dạng thì trả `None` |

`ProtocolError` là lỗi dùng khi frame sai định dạng.

## 3. lanchat/peers.py: danh sách người online

| Hàm | Làm gì |
|---|---|
| [`Peer.key`](lanchat/peers.py#L15) | Định danh peer bằng `(ip, port)`, vì một máy có thể chạy nhiều bản |
| [`PeerTable.__init__`](lanchat/peers.py#L20) | Tạo bảng rỗng và `Lock` |
| [`update`](lanchat/peers.py#L24) | Thêm hoặc làm mới peer; báo `new`, `renamed`, `status` hoặc không đổi |
| [`remove`](lanchat/peers.py#L41) | Gỡ peer khi nhận `LEAVE` |
| [`expire`](lanchat/peers.py#L45) | Gỡ những peer im lặng quá 10 giây và trả danh sách đã gỡ |
| [`list`](lanchat/peers.py#L51) | Trả bản sao danh sách đã sắp xếp, để bên đọc không đụng dữ liệu gốc |
| [`find`](lanchat/peers.py#L56) | Tìm theo số thứ tự trong `/list` hoặc theo tên |
| [`__len__`](lanchat/peers.py#L71) | Đếm số peer |

## 4. lanchat/discovery.py: tìm nhau qua UDP

| Hàm | Làm gì |
|---|---|
| [`make_udp_socket`](lanchat/discovery.py#L8) | Tạo socket UDP, đặt `SO_REUSEADDR` và `SO_BROADCAST` trước khi `bind` |
| [`_local_ips`](lanchat/discovery.py#L21) | Lấy các IP của máy mình |
| [`Discovery.__init__`](lanchat/discovery.py#L31) | Lưu tên, cổng, địa chỉ broadcast và hàm lấy trạng thái |
| [`start`](lanchat/discovery.py#L45) | Mở socket, chạy luồng phát và luồng nghe |
| [`announce_now`](lanchat/discovery.py#L51) | Đánh thức luồng phát để gửi `HELLO` ngay sau `/status` |
| [`stop`](lanchat/discovery.py#L54) | Gửi `LEAVE` 2 lần (UDP có thể mất gói) rồi đóng socket |
| [`_is_self`](lanchat/discovery.py#L71) | Lọc gói do chính mình phát |
| [`_broadcast_loop`](lanchat/discovery.py#L76) | Cứ 3 giây gửi `HELLO` |
| [`_listen_loop`](lanchat/discovery.py#L91) | Nhận gói UDP, đồng thời loại peer quá hạn |
| [`_handle_packet`](lanchat/discovery.py#L110) | Cập nhật bảng peer, in thông báo online, offline, đổi trạng thái |

## 5. lanchat/tcp_server.py: nhận kết nối

| Hàm | Làm gì |
|---|---|
| [`make_listen_socket`](lanchat/tcp_server.py#L9) | `socket` → `bind` → `listen`; trên Windows dùng `SO_EXCLUSIVEADDRUSE` để hai bản không chiếm cùng cổng |
| [`TcpServer.__init__`](lanchat/tcp_server.py#L25) | Lưu cổng, `chat`, `files`, giao diện |
| [`start`](lanchat/tcp_server.py#L34) | Mở socket và chạy luồng acceptor |
| [`stop`](lanchat/tcp_server.py#L41) | Đặt cờ dừng và đóng socket lắng nghe |
| [`_accept_loop`](lanchat/tcp_server.py#L49) | `accept()`; mỗi kết nối một luồng mới |
| [`_handle`](lanchat/tcp_server.py#L65) | Đọc frame đầu: `MSG` giao cho chat, `FILE` giao cho truyền file |

## 6. lanchat/chat.py: quản lý chat

### Connection (một kết nối tới một người)

| Hàm | Làm gì |
|---|---|
| [`__init__`](lanchat/chat.py#L9) | Lưu socket, bộ đọc frame, tên, khóa peer |
| [`send`](lanchat/chat.py#L20) | `sendall` trong `send_lock`, để hai luồng không ghi xen nhau |
| [`close`](lanchat/chat.py#L24) | Đóng đúng một lần, có thể gửi `BYE` trước, ghi lại ai là người đóng |

### ChatManager

| Hàm | Làm gì |
|---|---|
| [`__init__`](lanchat/chat.py#L46) | Tạo bảng kết nối, lịch sử, tin chưa đọc và `Lock` |
| [`_find_conn_locked`](lanchat/chat.py#L57) | Tìm kết nối theo `(ip, port)`, không thấy thì khớp theo tên và cổng. Gọi khi đã giữ lock |
| [`find_key_by_name`](lanchat/chat.py#L65) | Tìm người đã kết nối tới mình nhưng không có trong `/list` |
| [`current_peer`](lanchat/chat.py#L72) | Đang chat với ai |
| [`unread_count`](lanchat/chat.py#L78) | Số tin chưa đọc của một người |
| [`is_current`](lanchat/chat.py#L84) | Có phải người đang chat không |
| [`open_chat`](lanchat/chat.py#L90) | `/chat`: dùng lại hoặc mở kết nối mới, rồi in các tin chưa đọc |
| [`_register`](lanchat/chat.py#L129) | Lưu kết nối mới vào bảng |
| [`handle_incoming`](lanchat/chat.py#L135) | Người khác kết nối tới: đăng ký, xử lý tin đầu, rồi nghe tiếp |
| [`receive_loop`](lanchat/chat.py#L141) | Đọc `MSG` và `BYE` liên tục cho đến khi đứt |
| [`_on_message`](lanchat/chat.py#L164) | Đúng người đang chat thì in ngay, không thì tăng số chưa đọc |
| [`_on_closed`](lanchat/chat.py#L175) | Dọn kết nối, báo "left the chat" hoặc "lost". Im lặng nếu chính mình đóng |
| [`send_text`](lanchat/chat.py#L193) | Gửi tin tới người đang chat, từ chối tin quá 64 KB |
| [`leave`](lanchat/chat.py#L222) | Rời cuộc chat hiện tại, gửi `BYE` |
| [`close_all`](lanchat/chat.py#L234) | Đóng mọi kết nối khi thoát |

## 7. lanchat/file_transfer.py: gửi và nhận file

| Hàm | Làm gì |
|---|---|
| [`human_size`](lanchat/file_transfer.py#L23) | Đổi số byte thành B, KB, MB, GB |
| [`sanitize_filename`](lanchat/file_transfer.py#L31) | Bỏ đường dẫn và ký tự cấm, để người gửi không ghi được file ra ngoài `downloads/` |
| [`_Progress.__init__`](lanchat/file_transfer.py#L46) | Lưu nhãn và tổng số byte |
| [`_Progress.update`](lanchat/file_transfer.py#L52) | In tiến độ mỗi khi qua thêm 10% |
| [`FileTransfer.__init__`](lanchat/file_transfer.py#L61) | Lưu tên, thư mục nhận, tập socket đang truyền |
| [`_track`](lanchat/file_transfer.py#L69) | Ghi nhớ socket đang truyền |
| [`_untrack`](lanchat/file_transfer.py#L73) | Bỏ socket đã xong |
| [`stop`](lanchat/file_transfer.py#L77) | Khi thoát: ngắt các lượt truyền, chờ tối đa 2 giây để xóa file dở |
| [`send_file`](lanchat/file_transfer.py#L97) | Kiểm tra file có tồn tại rồi tạo luồng gửi |
| [`_send_worker`](lanchat/file_transfer.py#L117) | Mở kết nối riêng, gửi header `FILE`, rồi gửi từng khối 64 KB |
| [`_create`](lanchat/file_transfer.py#L152) | Tạo file không trùng tên (`a(1).txt`), chế độ `xb` để không ghi đè |
| [`receive`](lanchat/file_transfer.py#L164) | Nhận đủ số byte và ghi ra đĩa; lỗi giữa chừng thì xóa file |

## 8. lanchat/console.py: giữ dòng đang gõ

Ba hàm đầu có hai bản, một cho Windows (`msvcrt`) và một cho Linux/macOS (`termios`).

| Hàm | Làm gì |
|---|---|
| [`_get_key`](lanchat/console.py#L12) | Đọc một phím không cần Enter |
| [`_setup_terminal`](lanchat/console.py#L25) | Bật mã ANSI (Windows) hoặc chế độ đọc từng phím |
| [`_restore_terminal`](lanchat/console.py#L29) | Trả terminal về như cũ |
| [`display_width`](lanchat/console.py#L57) | Số cột chuỗi chiếm trên màn hình (emoji chiếm 2) |
| [`ConsoleUI.__init__`](lanchat/console.py#L67) | Tạo bộ đệm gõ và `screen_lock` |
| [`_erase_input`](lanchat/console.py#L76) | Xóa dòng đang gõ, kể cả khi dài nhiều dòng |
| [`_write`](lanchat/console.py#L86) | In, thay ký tự không hiển thị được thay vì báo lỗi |
| [`show_message`](lanchat/console.py#L93) | Xóa dòng nhập, in tin, vẽ lại chữ đang gõ, tất cả trong `screen_lock` |
| [`run`](lanchat/console.py#L103) | Vòng lặp đọc phím: Enter, Backspace, Ctrl+C, ký tự thường |
| [`_run_lines`](lanchat/console.py#L166) | Đọc cả dòng khi đầu vào không phải bàn phím |

## 9. lanchat/commands.py: xử lý lệnh

| Hàm | Làm gì |
|---|---|
| [`CommandHandler.__init__`](lanchat/commands.py#L16) | Tạo bảng tra từ tên lệnh sang hàm |
| [`handle`](lanchat/commands.py#L30) | Gọi `_handle`, bắt lỗi bất ngờ để chương trình không sập |
| [`_handle`](lanchat/commands.py#L37) | Bắt đầu bằng `/` là lệnh, còn lại là tin nhắn; `//abc` gửi tin `/abc` |
| [`cmd_help`](lanchat/commands.py#L57) | In danh sách lệnh |
| [`cmd_list`](lanchat/commands.py#L61) | In người online, trạng thái, số tin chưa đọc |
| [`cmd_chat`](lanchat/commands.py#L79) | Tìm người theo tên hoặc số rồi mở chat |
| [`cmd_send`](lanchat/commands.py#L94) | Gửi file cho người đang chat |
| [`cmd_leave`](lanchat/commands.py#L105) | Rời cuộc chat |
| [`cmd_status`](lanchat/commands.py#L108) | Đổi `online`/`away` và phát ngay |
| [`cmd_quit`](lanchat/commands.py#L117) | Trả `False` để vòng lặp chính dừng |

## 10. lanchat/app.py: ghép mọi thứ lại

| Hàm | Làm gì |
|---|---|
| [`validate_name`](lanchat/app.py#L16) | Tên không rỗng, không chứa `\|`, tối đa 64 byte |
| [`build_parser`](lanchat/app.py#L24) | Khai báo `--name`, `--port`, `--udp-port`, `--bcast`, `--downloads` |
| [`parse_args`](lanchat/app.py#L38) | Đọc và kiểm tra tham số |
| [`App.__init__`](lanchat/app.py#L51) | Tạo bảng peer, chat, file, server, discovery, bộ lệnh |
| [`start`](lanchat/app.py#L66) | Mở TCP rồi UDP; lỗi thì ném `StartupError` |
| [`shutdown`](lanchat/app.py#L85) | Gửi `BYE` → ngắt truyền file → gửi `LEAVE` → đóng server |

[config.py](lanchat/config.py) chỉ chứa hằng số (cổng, thời gian chờ, giới hạn kích thước). [\_\_init\_\_.py](lanchat/__init__.py) mô tả package.

---

## 11. tests/

### test_lanchat.py: test tự động

Chạy: `python -m unittest discover -s tests -v`

Phần hỗ trợ:

| Hàm | Làm gì |
|---|---|
| [`FakeUI.__init__`](tests/test_lanchat.py#L27), [`show_message`](tests/test_lanchat.py#L30) | Giao diện giả, ghi lại mọi dòng được in |
| [`FakeUI.has`](tests/test_lanchat.py#L33) | Kiểm tra đã in dòng chứa đoạn chữ nào chưa |
| [`wait_for`](tests/test_lanchat.py#L37) | Chờ đến khi điều kiện đúng, tối đa 10 giây (vì mạng chạy ở luồng khác) |
| [`Node.__init__`](tests/test_lanchat.py#L47) | Dựng một peer đầy đủ trên `127.0.0.1` với cổng ngẫu nhiên |
| [`Node.stop`](tests/test_lanchat.py#L57) | Đóng chat, file, server |
| [`sha256`](tests/test_lanchat.py#L63) | Mã băm để so sánh hai file |
| [`NetworkTests.setUp`](tests/test_lanchat.py#L104) | Tạo thư mục tạm và 2 peer trước mỗi test |

7 test:

| Test | Kiểm tra gì |
|---|---|
| [`test_sticky_and_split_frames`](tests/test_lanchat.py#L69) | 100 frame gửi dính nhau và 1 frame gửi từng byte đều đọc đúng |
| [`test_bad_input_rejected`](tests/test_lanchat.py#L84) | Header sai bị từ chối, gói UDP sai bị bỏ qua, tên file độc bị làm sạch |
| [`test_peer_expires_after_timeout`](tests/test_lanchat.py#L95) | Peer quá 10 giây bị loại |
| [`test_chat_unread_reply_and_leave`](tests/test_lanchat.py#L113) | Tin chưa đọc, trả lời trên cùng kết nối, rời chat |
| [`test_disconnect_is_reported`](tests/test_lanchat.py#L128) | Tắt ngang thì bên kia được báo mất kết nối |
| [`test_file_transfer_and_duplicate_name`](tests/test_lanchat.py#L137) | File nhận giống bản gốc, gửi lần hai đổi tên |
| [`test_interrupted_file_is_deleted`](tests/test_lanchat.py#L146) | Ngắt giữa chừng thì file dở bị xóa |

### echo_server.py và echo_client.py: bài mốc 1 (TCP)

| Hàm | Làm gì |
|---|---|
| [`handle_client`](tests/echo_server.py#L6) | Phục vụ một client: nhận gì gửi lại đúng thế |
| [`main` (server)](tests/echo_server.py#L21) | `bind` → `listen` → `accept`, mỗi client một luồng |
| [`recv_exact`](tests/echo_client.py#L5) | Đọc đủ n byte |
| [`main` (client)](tests/echo_client.py#L15) | Kết nối, gửi từng dòng, in lại phản hồi |

### udp_test.py: bài mốc 1 (UDP broadcast)

| Hàm | Làm gì |
|---|---|
| [`make_socket`](tests/udp_test.py#L13) | Tạo socket UDP cho phép broadcast và dùng chung cổng |
| [`listen`](tests/udp_test.py#L26) | Nhận và in gói `HELLO`, bỏ qua gói của mình |
| [`send`](tests/udp_test.py#L45) | Phát `HELLO` định kỳ |
| [`main`](tests/udp_test.py#L59) | Chọn vai `listen` hoặc `send`; `--both` làm cả hai |

### make_samples.py: tạo file mẫu

| Hàm | Làm gì |
|---|---|
| [`make`](tests/make_samples.py#L8) | Tạo file ngẫu nhiên đúng kích thước, đã có thì bỏ qua |
| [`main`](tests/make_samples.py#L22) | Tạo 1KB, 10MB, file rỗng, file tên tiếng Việt; `--big`, `--huge` thêm 100MB, 1GB |

`sample_files/` chứa các file mẫu đó, không có code.

## 12. docs/

Không có code. `docs/wireshark/` có `udp_broadcast.png` và `tcp_handshake.png`, **hiện cả hai đều rỗng (0 byte)**. Cần chụp lại trước khi nộp.

## 13. downloads/

Không có code. Đây là nơi chương trình lưu file nhận được. Hiện có `LAN_Chat_Socket_Project.docx`, là file đã được gửi sang khi chạy thử.

---

## Bốn hàm nên nắm chắc khi vấn đáp

| Câu hỏi | Hàm |
|---|---|
| Xử lý dính gói, vỡ gói thế nào? | `read_header`, `recv_exact` |
| Phục vụ nhiều kết nối cùng lúc thế nào? | `_accept_loop`, `_handle` |
| Tin từ người không đang chat thì sao? | `_on_message` |
| Tin đến không làm vỡ dòng đang gõ bằng cách nào? | `show_message` |
