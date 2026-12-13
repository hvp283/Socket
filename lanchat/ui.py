import threading
from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout


class ConsoleUI:
    PROMPT = "> "

    def __init__(self):
        self.session = PromptSession()
        self.lock = threading.Lock()
        self._patch_ctx = None

    def setup(self):
        """Kích hoạt patch_stdout để mọi lệnh print() từ luồng nền tự đẩy lên trên dòng nhập."""
        if self._patch_ctx is None:
            self._patch_ctx = patch_stdout()
            self._patch_ctx.__enter__()

    def restore(self):
        """Khôi phục lại stdout mặc định khi thoát chương trình."""
        if self._patch_ctx is not None:
            self._patch_ctx.__exit__(None, None, None)
            self._patch_ctx = None

    def print_line(self, text: str):
        """In thông báo an toàn từ bất kỳ luồng nào mà không làm vỡ chữ đang gõ."""
        with self.lock:
            print(text, flush=True)

    def read_line(self) -> str:
        """Đọc một dòng từ bàn phím; trả về '/quit' nếu nhấn Ctrl+C hoặc Ctrl+D."""
        try:
            return self.session.prompt(self.PROMPT)
        except (KeyboardInterrupt, EOFError):
            return "/quit"
