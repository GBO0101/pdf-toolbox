import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

from core import add_watermark


class PdfOperationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.source = self.folder / "source.pdf"
        with fitz.open() as document:
            document.new_page(width=600, height=800).insert_text((50, 100), "ORIGINAL")
            document.set_metadata({"title": "private title", "author": "private author"})
            document.save(self.source)

    def test_default_watermark_rotation_preserves_visible_text(self):
        output = self.folder / "watermark.pdf"
        add_watermark(str(self.source), str(output))
        with fitz.open(output) as document:
            text = document[0].get_text()
            self.assertIn("ORIGINAL", text)
            self.assertIn("CONFIDENTIAL", text)


    def test_compression_clears_persisted_metadata(self):
        from core import compress_pdf
        output = self.folder / "compressed.pdf"
        compress_pdf(str(self.source), str(output))
        with fitz.open(output) as document:
            self.assertEqual(document.metadata["title"], "")
            self.assertEqual(document.metadata["author"], "")
            self.assertIn("ORIGINAL", document[0].get_text())


    def test_images_keep_format_size_page_name_and_progress(self):
        from core import pdf_to_images
        from PIL import Image
        for format, extension in (("png", "png"), ("jpeg", "jpg"), ("webp", "webp")):
            with self.subTest(format=format):
                progress = []
                paths = pdf_to_images(
                    str(self.source), str(self.folder / format),
                    format=format, scale=1,
                    progress_callback=lambda current, total: progress.append((current, total)))
                self.assertEqual(paths, [str(self.folder / format / ("source." + extension))])
                self.assertEqual(progress, [(1, 1)])
                with Image.open(paths[0]) as image:
                    self.assertEqual(image.format, format.upper())
                    self.assertEqual(image.size, (600, 800))


    def test_multi_page_images_use_one_named_folder_in_serial_and_fallback(self):
        from core import pdf_to_images, pdf_to_images_parallel
        from PIL import Image
        source = self.folder / "期末.報告.v2.PDF"
        with fitz.open() as document:
            document.new_page(width=100, height=80)
            document.new_page(width=200, height=80)
            document.save(source)
        for convert in (pdf_to_images, pdf_to_images_parallel):
            with self.subTest(convert=convert.__name__):
                output = self.folder / convert.__name__
                paths = convert(str(source), str(output), scale=1)
                expected = [output / "期末.報告.v2" / "期末.報告.v2_1.png",
                            output / "期末.報告.v2" / "期末.報告.v2_2.png"]
                self.assertEqual(paths, [str(path) for path in expected])
                sizes = []
                for path in paths:
                    with Image.open(path) as image:
                        sizes.append(image.size)
                self.assertEqual(sizes, [(100, 80), (200, 80)])
                self.assertEqual(sorted(output.rglob("*.png")), expected)

    def test_pdf_operations_safely_replace_their_source(self):
        import core
        source = str(self.source)
        core.copy_pdf(source, source)
        core.compress_pdf(source, source)
        core.add_watermark(source, source, text="MARK")
        core.encrypt_pdf(source, source, "secret")
        core.unlock_pdf(source, source, "secret")
        other = self.folder / "last.pdf"
        with fitz.open() as document:
            document.new_page().insert_text((50, 100), "LAST")
            document.save(other)
        core.merge_pdfs([source, str(other)], source)
        with fitz.open(source) as document:
            self.assertEqual(len(document), 2)
            self.assertIn("ORIGINAL", document[0].get_text())
            self.assertIn("MARK", document[0].get_text())
            self.assertIn("LAST", document[1].get_text())
        self.assertEqual(list(self.folder.glob(".pdftoolbox-*")), [])


    def test_text_export_cannot_destroy_the_source_pdf(self):
        from core import pdf_to_text
        before = self.source.read_bytes()
        with self.assertRaises(ValueError):
            pdf_to_text(str(self.source), str(self.source))
        self.assertEqual(self.source.read_bytes(), before)


    def test_chinese_watermark_and_all_positions(self):
        from core import add_watermark
        output = self.folder / "chinese.pdf"
        add_watermark(str(self.source), str(output), text="繁體中文")
        with fitz.open(output) as document:
            self.assertIn("繁體中文", document[0].get_text())
        for position in ("top-left", "top-right", "bottom-left", "bottom-right"):
            with self.subTest(position=position):
                add_watermark(str(self.source), str(output), text="MARK",
                              font_size=24, rotation=-30, position=position)
                with fitz.open(output) as document:
                    box = document[0].search_for("MARK")[0]
                    center = (box.tl + box.br) / 2
                    self.assertEqual(center.y < 400, position.startswith("top"))
                    self.assertEqual(center.x < 300, position.endswith("left"))
                    self.assertTrue(document[0].rect.contains(box))
        add_watermark(str(self.source), str(output), text="MARK", position="tile")
        with fitz.open(output) as document:
            self.assertGreater(document[0].get_text().count("MARK"), 2)

    def test_parallel_images_are_in_page_order_with_complete_progress(self):
        from core import pdf_to_images_parallel
        from PIL import Image
        source = self.folder / "five.pdf"
        with fitz.open() as document:
            for width in (100, 200, 300, 400, 500):
                document.new_page(width=width, height=80).insert_text((10, 30), "PAGE")
            document.save(source)
        progress = []
        paths = pdf_to_images_parallel(
            str(source), str(self.folder / "parallel"), format="webp",
            scale=1, max_workers=2,
            progress_callback=lambda current, total: progress.append((current, total)))
        self.assertEqual(paths, [str(self.folder / "parallel" / "five" / name)
                               for name in ("five_1.webp", "five_2.webp", "five_3.webp",
                                            "five_4.webp", "five_5.webp")])
        self.assertEqual(progress, [(1, 5), (2, 5), (3, 5), (4, 5), (5, 5)])
        sizes = []
        for path in paths:
            with Image.open(path) as image:
                self.assertEqual(image.format, "WEBP")
                sizes.append(image.size)
        self.assertEqual(sizes, [(100, 80), (200, 80), (300, 80), (400, 80), (500, 80)])

    def test_lossy_image_quality_changes_encoded_output(self):
        import io
        import random
        from PIL import Image
        from core import pdf_to_images
        image = Image.frombytes("RGB", (128, 128), random.Random(0).randbytes(128 * 128 * 3))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        image.close()
        source = self.folder / "noise.pdf"
        with fitz.open() as document:
            page = document.new_page(width=128, height=128)
            page.insert_image(page.rect, stream=buffer.getvalue())
            document.save(source)
        for format in ("jpeg", "webp"):
            sizes = []
            for quality in (10, 95):
                paths = pdf_to_images(
                    str(source), str(self.folder / (format + str(quality))),
                    format=format, scale=1, quality=quality)
                sizes.append(Path(paths[0]).stat().st_size)
            self.assertLess(sizes[0], sizes[1])

    def test_encrypt_requires_password_and_unlock_removes_encryption(self):
        from core import encrypt_pdf, unlock_pdf, is_pdf_encrypted
        for method in ("aes-128", "aes-256"):
            with self.subTest(method=method):
                encrypted = self.folder / (method + ".pdf")
                output = self.folder / "plain.pdf"
                encrypt_pdf(str(self.source), str(encrypted), "secret", method=method)
                self.assertTrue(is_pdf_encrypted(str(encrypted)))
                with fitz.open(encrypted) as document:
                    self.assertTrue(document.needs_pass)
                    self.assertEqual(document.authenticate("wrong"), 0)
                    self.assertGreater(document.authenticate("secret"), 0)
                    self.assertIn("ORIGINAL", document[0].get_text())
                output.write_bytes(b"existing destination")
                with self.assertRaises(ValueError):
                    unlock_pdf(str(encrypted), str(output), "wrong")
                self.assertEqual(output.read_bytes(), b"existing destination")
                unlock_pdf(str(encrypted), str(output), "secret")
                with fitz.open(output) as document:
                    self.assertFalse(document.is_encrypted)
                    self.assertIn("ORIGINAL", document[0].get_text())
        self.assertEqual(list(self.folder.glob(".pdftoolbox-*")), [])

    def test_text_exports_keep_content_and_page_header(self):
        from core import pdf_to_text
        from docx import Document
        text, word = self.folder / "out.txt", self.folder / "out.docx"
        pdf_to_text(str(self.source), str(text))
        pdf_to_text(str(self.source), str(word), format="docx")
        for content in (text.read_text(encoding="utf-8"),
                        "\n".join(paragraph.text for paragraph in Document(word).paragraphs)):
            self.assertIn("ORIGINAL", content)
            self.assertIn("=== 第 1 頁 ===", content)

    def test_failed_operations_preserve_input_destination_and_remove_temporary_files(self):
        from core import merge_pdfs
        from unittest.mock import patch
        output = self.folder / "existing.pdf"
        output.write_bytes(b"existing destination")
        before = self.source.read_bytes()
        with self.assertRaises(Exception):
            merge_pdfs([str(self.source), str(self.folder / "missing.pdf")], str(output))
        self.assertEqual(output.read_bytes(), b"existing destination")
        with patch("core.os.replace", side_effect=PermissionError("destination busy")):
            with self.assertRaises(PermissionError):
                add_watermark(str(self.source), str(output))
        self.assertEqual(output.read_bytes(), b"existing destination")
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(list(self.folder.glob(".pdftoolbox-*")), [])


if __name__ == "__main__":
    unittest.main()
