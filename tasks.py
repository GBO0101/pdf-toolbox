"""背景執行緒只傳遞資料；呼叫端在主執行緒輪詢結果。"""

from dataclasses import dataclass
from queue import Empty, Queue
from threading import Thread
from typing import Callable, Optional


@dataclass(frozen=True)
class TaskEvent:
    kind: str
    message: str
    output_path: Optional[str] = None
    progress: int = 0


class TaskRunner:
    def __init__(self):
        self._events = Queue()
        self._thread = None
        self._closing = False

    @property
    def busy(self):
        return self._thread is not None

    @property
    def ready_to_close(self):
        return self._closing and not self.busy

    def request_close(self):
        self._closing = True

    def start(self, work: Callable):
        if self._closing:
            raise RuntimeError("程式正在關閉")
        if self.busy:
            raise RuntimeError("已有任務正在處理")

        def run():
            try:
                message, output_path = work(
                    lambda message, progress: self._events.put(
                        TaskEvent("progress", message, progress=progress)))
            except Exception as error:
                event = TaskEvent("error", str(error))
            else:
                event = TaskEvent("success", message, output_path)
            self._events.put(event)

        self._thread = Thread(target=run, daemon=False)
        try:
            self._thread.start()
        except Exception:
            self._thread = None
            raise

    def poll(self):
        events = []
        while True:
            try:
                event = self._events.get_nowait()
            except Empty:
                return events
            events.append(event)
            if event.kind in ("success", "error"):
                self._thread.join()
                self._thread = None
