"""WPS / Word 轉 PDF，只操作本次建立的 COM 實例。"""

import os
from file_output import atomic_output


def word_to_pdf(input_path: str, output_path: str) -> str:
    abs_in = os.path.abspath(input_path)
    abs_out = os.path.abspath(output_path)
    if os.path.normcase(os.path.realpath(abs_in)) == os.path.normcase(os.path.realpath(abs_out)):
        raise ValueError("輸入與輸出不能是同一個 Word 檔案")
    try:
        import pythoncom
        import win32com.client
    except ImportError as error:
        raise RuntimeError("需要 pywin32 模組，請執行: pip install pywin32") from error

    pythoncom.CoInitialize()
    app = document = None
    try:
        # Keep temporary output alive until all COM resources have closed.
        with atomic_output(abs_out, suffix=".pdf") as temporary:
            try:
                for prog_id in ("Kwps.Application", "Word.Application"):
                    try:
                        app = win32com.client.DispatchEx(prog_id)
                        break
                    except Exception:
                        continue
                if app is None:
                    raise RuntimeError("找不到 WPS 或 Microsoft Word，請確認已安裝 WPS Office 或 Microsoft Word")
                app.Visible = False
                app.DisplayAlerts = 0
                if prog_id == "Word.Application":
                    app.AutomationSecurity = 3
                document = app.Documents.Open(abs_in, ReadOnly=True, AddToRecentFiles=False)
                document.SaveAs(temporary, FileFormat=17)
                document.Close(False)
                document = None
                app.Quit()
                app = None
            finally:
                if document is not None:
                    try:
                        document.Close(False)
                    except Exception:
                        pass
                if app is not None:
                    try:
                        app.Quit()
                    except Exception:
                        pass
        return output_path
    except Exception as error:
        raise RuntimeError(f"轉換失敗：{error}") from error
    finally:
        pythoncom.CoUninitialize()

