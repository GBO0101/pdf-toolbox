import os, sys, tempfile, time, tkinter as tk, json
from pathlib import Path
from unittest.mock import patch
import pymupdf
import pythoncom, win32com.client
from docx import Document
from main import PDFToolboxApp
from core import word_to_pdf

def verify_pdf(path, expected):
    with pymupdf.open(path) as doc:
        assert doc.is_pdf and len(doc)==1
        assert expected in doc[0].get_text(),doc[0].get_text()

def run():
    with tempfile.TemporaryDirectory(prefix="pdf-qa-real-word-") as tmp:
        rootdir=Path(tmp)
        docx=rootdir/"source.docx"
        doc=Document();doc.add_paragraph("PDF TOOLBOX QA WORD DOCX 20261226");doc.save(docx)
        # Real GUI button and actual Word COM conversion, not mocked.
        r=tk.Tk();r.attributes("-alpha",0);r.geometry("900x800")
        errors=[];r.report_callback_exception=lambda k,v,t:errors.append(v)
        app=PDFToolboxApp(r)
        try:
            with patch("main.filedialog.askopenfilenames",return_value=(str(docx),)):
                app._on_add_files()
            app._on_tool_select("wordtopdf")
            out=rootdir/"docx.pdf"
            start=time.monotonic()
            with patch("main.filedialog.asksaveasfilename",return_value=str(out)):
                app._do_wordtopdf()
            assert app.processing,"actual conversion not submitted"
            deadline=time.monotonic()+35
            while app.processing and time.monotonic()<deadline:
                r.update();time.sleep(.03)
            assert not app.processing,"Word GUI conversion timed out"
            r.update()
            assert not errors,errors
            assert out.exists(),"conversion did not produce PDF"
            verify_pdf(out,"PDF TOOLBOX QA WORD DOCX 20261226")
            assert docx.exists()
            print(json.dumps({"case":"real_word_docx_gui","elapsed_s":round(time.monotonic()-start,3),"pass":True}),flush=True)
        finally:
            if r.winfo_exists():
                app._on_close()
        # Create a legacy DOC using only a new hidden COM instance and synthetic file.
        pythoncom.CoInitialize()
        word=source=None
        old=rootdir/"legacy.doc"
        try:
            word=win32com.client.DispatchEx("Word.Application")
            word.Visible=False;word.DisplayAlerts=0
            word.AutomationSecurity=3
            source=word.Documents.Add()
            source.Content.Text="PDF TOOLBOX QA LEGACY DOC"
            source.SaveAs2(str(old),FileFormat=0)
            source.Close(False);source=None
            word.Quit();word=None
        finally:
            if source is not None:source.Close(False)
            if word is not None:word.Quit()
            pythoncom.CoUninitialize()
        out=rootdir/"legacy.pdf";start=time.monotonic()
        word_to_pdf(str(old),str(out))
        verify_pdf(out,"PDF TOOLBOX QA LEGACY DOC")
        print(json.dumps({"case":"real_word_doc","elapsed_s":round(time.monotonic()-start,3),"pass":True}),flush=True)

if __name__=="__main__":
    run()

