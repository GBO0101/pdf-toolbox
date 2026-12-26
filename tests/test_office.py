import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from core import word_to_pdf


class WordConversionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.source = self.folder / "source.docx"
        self.source.write_bytes(b"original word")
        self.output = self.folder / "result.pdf"
        self.pythoncom = types.ModuleType("pythoncom")
        self.pythoncom.CoInitialize = Mock()
        self.pythoncom.CoUninitialize = Mock()
        self.app = Mock()
        self.document = self.app.Documents.Open.return_value
        self.document.SaveAs.side_effect = (
            lambda path, **kwargs: Path(path).write_bytes(b"%PDF converted"))
        self.client = types.ModuleType("win32com.client")
        self.client.DispatchEx = Mock(return_value=self.app)
        self.client.Dispatch = Mock(
            side_effect=AssertionError("must not attach existing Office"))
        win32com = types.ModuleType("win32com")
        win32com.client = self.client
        modules = patch.dict(sys.modules, {
            "pythoncom": self.pythoncom,
            "win32com": win32com,
            "win32com.client": self.client})
        modules.start()
        self.addCleanup(modules.stop)

    def test_wps_uses_own_instance_and_releases_resources(self):
        result = word_to_pdf(str(self.source), str(self.output))
        self.assertEqual(result, str(self.output))
        self.assertEqual(self.output.read_bytes(), b"%PDF converted")
        self.assertEqual(self.source.read_bytes(), b"original word")
        self.client.DispatchEx.assert_called_once_with("Kwps.Application")
        self.client.Dispatch.assert_not_called()
        self.document.Close.assert_called_once_with(False)
        self.app.Quit.assert_called_once_with()
        self.pythoncom.CoInitialize.assert_called_once_with()
        self.pythoncom.CoUninitialize.assert_called_once_with()
        self.assertEqual(list(self.folder.glob(".pdftoolbox-*")), [])


    def test_word_is_fallback_when_wps_is_unavailable(self):
        self.client.DispatchEx.side_effect = [OSError("WPS missing"), self.app]
        word_to_pdf(str(self.source), str(self.output))
        self.assertEqual(self.client.DispatchEx.call_args_list,
                         [call("Kwps.Application"), call("Word.Application")])
        self.assertEqual(self.app.AutomationSecurity, 3)
        self.assertEqual(self.output.read_bytes(), b"%PDF converted")
        self.pythoncom.CoUninitialize.assert_called_once_with()

    def test_failed_save_preserves_destination_and_releases_resources(self):
        self.output.write_bytes(b"existing destination")
        self.document.SaveAs.side_effect = RuntimeError("save failed")
        with self.assertRaisesRegex(RuntimeError, "save failed"):
            word_to_pdf(str(self.source), str(self.output))
        self.assertEqual(self.output.read_bytes(), b"existing destination")
        self.document.Close.assert_called_once_with(False)
        self.app.Quit.assert_called_once_with()
        self.pythoncom.CoUninitialize.assert_called_once_with()
        self.assertEqual(list(self.folder.glob(".pdftoolbox-*")), [])

    def test_failed_open_still_quits_and_uninitializes_com(self):
        self.app.Documents.Open.side_effect = RuntimeError("open failed")
        with self.assertRaisesRegex(RuntimeError, "open failed"):
            word_to_pdf(str(self.source), str(self.output))
        self.document.Close.assert_not_called()
        self.app.Quit.assert_called_once_with()
        self.pythoncom.CoUninitialize.assert_called_once_with()
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.folder.glob(".pdftoolbox-*")), [])

    def test_missing_office_releases_com_without_creating_output(self):
        self.client.DispatchEx.side_effect = OSError("not installed")
        with self.assertRaisesRegex(RuntimeError, "找不到 WPS"):
            word_to_pdf(str(self.source), str(self.output))
        self.app.Quit.assert_not_called()
        self.pythoncom.CoUninitialize.assert_called_once_with()
        self.assertFalse(self.output.exists())

    def test_word_source_cannot_be_replaced_with_pdf(self):
        with self.assertRaises(ValueError):
            word_to_pdf(str(self.source), str(self.source))
        self.assertEqual(self.source.read_bytes(), b"original word")
        self.pythoncom.CoInitialize.assert_not_called()

    def test_failed_close_still_releases_app_and_preserves_destination(self):
        self.output.write_bytes(b"existing destination")
        self.document.Close.side_effect = RuntimeError("close failed")
        with self.assertRaisesRegex(RuntimeError, "close failed"):
            word_to_pdf(str(self.source), str(self.output))
        self.app.Quit.assert_called_once_with()
        self.pythoncom.CoUninitialize.assert_called_once_with()
        self.assertEqual(self.output.read_bytes(), b"existing destination")
        self.assertEqual(list(self.folder.glob(".pdftoolbox-*")), [])

    def test_failed_quit_still_uninitializes_com_and_preserves_destination(self):
        self.output.write_bytes(b"existing destination")
        self.app.Quit.side_effect = RuntimeError("quit failed")
        with self.assertRaisesRegex(RuntimeError, "quit failed"):
            word_to_pdf(str(self.source), str(self.output))
        self.pythoncom.CoUninitialize.assert_called_once_with()
        self.assertEqual(self.output.read_bytes(), b"existing destination")
        self.assertEqual(list(self.folder.glob(".pdftoolbox-*")), [])


if __name__ == "__main__":
    unittest.main()
