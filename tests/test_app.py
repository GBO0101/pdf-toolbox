"""透過實際 Tk 按鈕與事件檢查流程，不比較畫面像素。"""

import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz
from docx import Document

from main import PDFToolboxApp


class DesktopFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.root.geometry("1000x900")
        self.closed = False
        self.errors = []
        self.root.report_callback_exception = (
            lambda kind, value, trace: self.errors.append(value))
        self.app = PDFToolboxApp(self.root)
        self.addCleanup(self.close_window)
        self.inputs = []
        for name, text in [("first.pdf", "FIRST"), ("second.pdf", "SECOND")]:
            path = self.folder / name
            with fitz.open() as document:
                document.new_page(width=400, height=400).insert_text((50, 100), text)
                document.save(path)
            self.inputs.append(str(path))
        self.root.update()

    def close_window(self):
        if self.closed:
            return
        if self.app.processing:
            self.wait_for_job()
        callback = self.root.protocol("WM_DELETE_WINDOW")
        self.root.tk.call(callback)
        self.closed = True

    def widgets(self):
        pending = [self.root]
        while pending:
            widget = pending.pop()
            pending.extend(reversed(widget.winfo_children()))
            yield widget

    def button(self, text):
        return next(w for w in self.widgets()
                    if isinstance(w, tk.Button) and str(w.cget("text")).removeprefix("▶  ") == text)

    def add_files(self, paths):
        with patch("main.filedialog.askopenfilenames", return_value=tuple(paths)):
            self.button("🗁 新增檔案").invoke()
        self.root.update()
        self.assertFalse(self.errors, self.errors)

    def choose(self, label):
        widget = next(w for w in self.widgets()
                      if isinstance(w, tk.Label) and w.cget("text") == label)
        widget.event_generate("<Button-1>")
        self.root.update()
        self.assertFalse(self.errors, self.errors)

    def wait_for_job(self):
        deadline = time.monotonic() + 15
        while self.app.processing and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.005)
        self.assertFalse(self.app.processing, "處理未在期限內結束")
        self.root.update()
        self.assertFalse(self.errors, self.errors)

    def process(self, button, output, directory=False):
        dialog = "askdirectory" if directory else "asksaveasfilename"
        before = self.app.files
        with patch("main.filedialog." + dialog, return_value=str(output)):
            self.button(button).invoke()
        self.assertTrue(self.app.processing)
        self.assertEqual(self.button("清空").cget("state"), "disabled")
        self.button("清空").invoke()
        self.assertEqual(self.app.files, before)
        self.wait_for_job()
        self.assertEqual(self.button("清空").cget("state"), "normal")
        self.assertTrue(Path(output).exists())

    def texts(self):
        return [str(w.cget("text")) for w in self.widgets() if "text" in w.keys()]

    def test_pdf_tools_keep_working_through_the_desktop_controls(self):
        self.add_files(self.inputs)
        merged = self.folder / "merged.pdf"
        self.process("開始合併全部 2 個檔案", merged)
        with fitz.open(merged) as document:
            self.assertEqual([page.get_text().strip() for page in document],
                             ["FIRST", "SECOND"])

        self.choose("壓縮 PDF")
        compressed = self.folder / "compressed.pdf"
        self.process("開始壓縮", compressed)
        with fitz.open(compressed) as document:
            self.assertEqual(document[0].get_text().strip(), "FIRST")

        self.choose("新增浮水印")
        watermark = self.folder / "watermark.pdf"
        self.process("新增浮水印", watermark)
        with fitz.open(watermark) as document:
            self.assertIn("FIRST", document[0].get_text())
            self.assertIn("CONFIDENTIAL", document[0].get_text())

        self.choose("PDF 轉圖片")
        images = self.folder / "images"
        self.process("開始轉換", images, directory=True)
        self.assertTrue((images / "first.png").exists())

        self.choose("安全性")
        copy = self.folder / "unlocked.pdf"
        self.process("執行", copy)
        with fitz.open(copy) as document:
            self.assertFalse(document.is_encrypted)
            self.assertEqual(document[0].get_text().strip(), "FIRST")

        self.choose("PDF 轉文字")
        text = self.folder / "output.txt"
        self.process("提取文字", text)
        self.assertIn("FIRST", text.read_text(encoding="utf-8"))
        self.choose("PDF 轉文字")
        radio = next(w for w in self.widgets() if isinstance(w, tk.Radiobutton)
                     and w.cget("text") == "DOCX (Word)")
        radio.invoke()
        word = self.folder / "output.docx"
        self.process("提取文字", word)
        self.assertIn("FIRST", "\n".join(p.text for p in Document(word).paragraphs))

    def test_failed_pdf_job_shows_error_and_allows_retry(self):
        invalid = self.folder / "broken.pdf"
        invalid.write_bytes(b"this is not a PDF")
        self.add_files([str(invalid)])
        self.choose("壓縮 PDF")
        output = self.folder / "bad-output.pdf"
        with patch("main.filedialog.asksaveasfilename", return_value=str(output)):
            self.button("開始壓縮").invoke()
        self.wait_for_job()
        self.assertIn("❌ 處理失敗", self.texts())
        self.assertEqual(self.button("開始壓縮").cget("state"), "normal")
        self.assertFalse(output.exists())
        self.button("清空").invoke()
        self.add_files(self.inputs[:1])
        self.choose("壓縮 PDF")
        self.process("開始壓縮", self.folder / "retry.pdf")

    def test_word_selection_and_dialog_cancel_do_not_start_a_job(self):
        word = self.folder / "input.docx"
        document = Document()
        document.add_paragraph("WORD INPUT")
        document.save(word)
        self.add_files([str(word)] + self.inputs[:1])
        self.choose("壓縮 PDF")
        expected = "原始大小: "
        size_labels = [text for text in self.texts() if text.startswith(expected)]
        from core import get_file_size_str
        self.assertEqual(size_labels, [
            expected + get_file_size_str(Path(self.inputs[0]).stat().st_size)])
        self.choose("WPS 轉 PDF")
        with patch("main.filedialog.asksaveasfilename", return_value=""):
            self.button("轉換為 PDF").invoke()
        self.assertFalse(self.errors, self.errors)
        self.assertFalse(self.app.processing)

    def test_image_dialog_defaults_to_pdf_folder_and_cancel_keeps_idle(self):
        self.add_files(self.inputs[:1])
        self.choose("PDF 轉圖片")
        with patch("main.filedialog.askdirectory", return_value="") as dialog:
            self.button("開始轉換").invoke()
        self.assertEqual(dialog.call_args.kwargs.get("initialdir"), str(self.folder))
        self.assertFalse(self.app.processing)
        self.assertEqual(self.button("清空").cget("state"), "normal")
        self.assertEqual(list(self.folder.glob("*.png")), [])
        self.process("開始轉換", self.folder, directory=True)
        self.assertTrue((self.folder / "first.png").exists())
        self.assertTrue(Path(self.inputs[0]).exists())

    def test_progress_and_close_wait_for_the_running_job(self):
        import os
        from threading import Event
        source = self.folder / "two-pages.pdf"
        with fitz.open() as document:
            document.new_page().insert_text((50, 100), "ONE")
            document.new_page().insert_text((50, 100), "TWO")
            document.save(source)
        self.add_files([str(source)])
        self.choose("PDF 轉圖片")
        entered, release = Event(), Event()
        original_replace = os.replace

        def hold_second_page(temporary, destination):
            if Path(destination).name == "two-pages_2.png":
                entered.set()
                if not release.wait(15):
                    raise TimeoutError("測試未放行第二頁")
            return original_replace(temporary, destination)

        output = self.folder / "close-images"
        with patch("core.os.replace", side_effect=hold_second_page):
            with patch("main.filedialog.askdirectory", return_value=str(output)):
                self.button("開始轉換").invoke()
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    self.root.update()
                    if entered.is_set() and any("第 1/2" in text for text in self.texts()):
                        break
                    time.sleep(0.005)
                self.assertTrue(entered.is_set())
                self.assertTrue(self.app.processing)
                bar = next(w for w in self.widgets()
                           if isinstance(w, tk.Canvas) and int(w.cget("height")) == 8)
                self.assertTrue(bar.find_all(), "進度列完成配置後仍未繪製")
                rectangle = bar.coords(bar.find_all()[0])
                self.assertGreater(rectangle[2], rectangle[0])
                self.root.tk.call(self.root.protocol("WM_DELETE_WINDOW"))
                self.assertTrue(self.root.winfo_exists())
                self.assertTrue(self.app.processing)
            finally:
                release.set()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                self.root.update()
                try:
                    alive = self.root.winfo_exists()
                except tk.TclError:
                    alive = False
                if not alive:
                    self.closed = True
                    break
                time.sleep(0.005)
        self.assertTrue(self.closed)
        self.assertFalse(self.errors, self.errors)
        self.assertTrue((output / "two-pages" / "two-pages_1.png").exists())
        self.assertTrue((output / "two-pages" / "two-pages_2.png").exists())


if __name__ == "__main__":
    unittest.main()
