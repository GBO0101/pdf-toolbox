"""System-level regression cases; only disposable synthetic documents."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import pymupdf as fitz
from PIL import Image
from docx import Document
import core

def make_pdf(path, texts, size=(240, 180), color=None, rotation=0):
    with fitz.open() as doc:
        for value in texts:
            p = doc.new_page(width=size[0], height=size[1])
            if color:
                p.draw_rect(p.rect, color=color, fill=color)
            p.insert_text((10, 25), value, fontsize=11)
            if rotation:
                p.set_rotation(rotation)
        doc.save(path)
    return str(path)

def texts(path):
    with fitz.open(path) as doc:
        return [p.get_text().strip() for p in doc]

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

class SystemQA(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pdf-qa-")
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.a = make_pdf(self.d/"a.pdf", ["A-001","A-002"])
        self.b = make_pdf(self.d/"b.pdf", ["B-001"])

    def test_long_cross_tool_chain_and_individual_source_ids(self):
        hashes = {p:sha(p) for p in [self.a,self.b]}
        m=self.d/"merged.pdf"; c=self.d/"compressed.pdf"; w=self.d/"marked.pdf"
        e=self.d/"locked.pdf"; u=self.d/"plain.pdf"; t=self.d/"actual.txt"; d=self.d/"actual.docx"
        core.merge_pdfs([self.b,self.a],str(m))
        self.assertEqual(texts(m),["B-001","A-001","A-002"])
        core.compress_pdf(str(m),str(c),0.1)
        self.assertEqual(texts(c),["B-001","A-001","A-002"])
        core.add_watermark(str(c),str(w),text="QA",font_size=16,rotation=0)
        expected=["B-001","A-001","A-002"]
        for actual, ident in zip(texts(w),expected,strict=True):
            self.assertIn(ident,actual);self.assertIn("QA",actual)
            for other in set(expected)-{ident}:self.assertNotIn(other,actual)
        core.encrypt_pdf(str(w),str(e),"fixture-pass",method="aes-256")
        with fitz.open(e) as doc:
            self.assertTrue(doc.needs_pass);self.assertEqual(doc.authenticate("bad"),0)
        core.unlock_pdf(str(e),str(u),"fixture-pass")
        self.assertEqual(texts(u),texts(w))
        paths=core.pdf_to_images_parallel(str(u),str(self.d/"images"),scale=2,max_workers=2)
        self.assertEqual(len(paths),3)
        for p in paths:
            with Image.open(p) as image:self.assertEqual(image.size,(480,360))
        core.pdf_to_text(str(u),str(t));core.pdf_to_text(str(u),str(d),format="docx")
        for ident in expected:
            self.assertIn(ident,t.read_text(encoding="utf-8"))
            self.assertIn(ident,"\n".join(p.text for p in Document(d).paragraphs))
        self.assertEqual({p:sha(p) for p in hashes},hashes)
        self.assertFalse(list(self.d.rglob(".pdftoolbox-*")))

    def test_merge_many_sources_and_exact_order(self):
        paths=[];expected=[]
        for i in range(64):
            ident=f"ORDER-{i:03d}";paths.append(make_pdf(self.d/f"{i}.pdf",[ident],size=(120,100)));expected.append(ident)
        started=time.monotonic()
        core.merge_pdfs(paths[::-1],str(self.d/"many.pdf"))
        self.assertEqual(texts(self.d/"many.pdf"),expected[::-1])
        print(f"QA_METRIC merge_sources=64 elapsed_s={time.monotonic()-started:.3f}",flush=True)

    def test_image_formats_scales_and_quality_extremes(self):
        for fmt in ("png","jpeg","webp"):
            for scale in (1,2,3,4):
                for quality in ((10,100) if fmt!="png" else (90,)):
                    with self.subTest(fmt=fmt,scale=scale,quality=quality):
                        out=self.d/f"{fmt}-{scale}-{quality}"
                        paths=core.pdf_to_images(self.a,str(out),format=fmt,scale=scale,quality=quality)
                        self.assertEqual(len(paths),2)
                        for p in paths:
                            with Image.open(p) as image:
                                self.assertEqual(image.size,(240*scale,180*scale))
                                self.assertEqual(image.format,fmt.upper())

    def test_many_pages_parallel_and_progress(self):
        for count in (16,64,128):
            p=make_pdf(self.d/f"load-{count}.pdf",[f"P{i}" for i in range(count)],size=(120,100))
            started=time.monotonic();progress=[]
            paths=core.pdf_to_images_parallel(p,str(self.d/f"load-{count}"),scale=1,max_workers=4,progress_callback=lambda current,total:progress.append((current,total)))
            elapsed=time.monotonic()-started
            self.assertEqual(progress,[(i,count) for i in range(1,count+1)])
            self.assertEqual(len(paths),count)
            self.assertEqual([Path(x).stem.rsplit("_",1)[1] for x in paths],list(map(str,range(1,count+1))))
            self.assertTrue(all(Path(x).is_file() for x in paths))
            print(f"QA_METRIC pages={count} workers=4 elapsed_s={elapsed:.3f} pages_per_s={count/elapsed:.2f}",flush=True)
            self.assertLess(elapsed,60,"QA isolation budget exceeded")

    def test_sustained_repeated_operations_and_no_temp_leaks(self):
        start=time.monotonic()
        o=self.d/"repeat.pdf";t=self.d/"repeat.txt"
        for _ in range(60):
            core.compress_pdf(self.a,str(o),0.6)
            core.pdf_to_text(str(o),str(t))
            self.assertIn("A-002",t.read_text(encoding="utf8"))
        print(f"QA_METRIC repeated_chains=60 elapsed_s={time.monotonic()-start:.3f}",flush=True)
        self.assertFalse(list(self.d.rglob(".pdftoolbox-*")))

    def test_wrong_password_preserves_existing_destination(self):
        e=self.d/"locked.pdf";out=self.d/"existing.pdf"
        core.encrypt_pdf(self.a,str(e),"fixture-password")
        make_pdf(out,["KEEP"])
        h=sha(out)
        with self.assertRaises(ValueError):core.unlock_pdf(str(e),str(out),"incorrect")
        self.assertEqual(sha(out),h)
        self.assertTrue(core.is_pdf_encrypted(str(e)))

    def test_copy_must_not_remove_password_restrictions(self):
        p=self.d/"owner-only.pdf"
        with fitz.open(self.a) as doc:
            doc.save(p,encryption=fitz.PDF_ENCRYPT_AES_256,user_pw="",owner_pw="fixture-owner",permissions=fitz.PDF_PERM_PRINT)
        self.assertTrue(core.is_pdf_encrypted(str(p)))
        out=self.d/"existing.pdf";make_pdf(out,["KEEP"]);h=sha(out)
        with self.assertRaises(ValueError):core.copy_pdf(str(p),str(out))
        self.assertEqual(sha(out),h)
        with self.assertRaises(ValueError):core.unlock_pdf(str(p),str(out),"incorrect")
        self.assertEqual(sha(out),h)
        core.unlock_pdf(str(p),str(out),"fixture-owner")
        self.assertEqual(texts(out),["A-001","A-002"])
        self.assertFalse(core.is_pdf_encrypted(str(out)))

    def test_password_invalid_values_do_not_create_unprotected_output(self):
        out=self.d/"no.pdf"
        for password,method in (("","aes-256"),("abc","aes-256"),("abcd","unknown")):
            with self.subTest(password_length=len(password),method=method):
                with self.assertRaises(ValueError):core.encrypt_pdf(self.a,str(out),password,method)
                self.assertFalse(out.exists())

    def test_normal_operations_do_not_silently_strip_owner_only_encryption(self):
        p=self.d/"protected.pdf"
        with fitz.open(self.a) as doc:
            doc.save(p,encryption=fitz.PDF_ENCRYPT_AES_256,user_pw="",owner_pw="fixture-owner",permissions=fitz.PDF_PERM_PRINT)
        for operation in (lambda out:core.compress_pdf(str(p),str(out)),lambda out: core.add_watermark(str(p),str(out),text="QA"),lambda out:core.merge_pdfs([str(p),self.b],str(out))):
            out=self.d/"protected-out.pdf"
            with self.assertRaises(ValueError):operation(out)
            self.assertFalse(out.exists())

    def test_false_pdf_masquerade_rejected(self):
        bad=self.d/"image.pdf"
        with Image.new("RGB",(16,16),"white") as picture:picture.save(bad,format="PNG")
        with self.assertRaises((ValueError,RuntimeError)):core.pdf_to_images(str(bad),str(self.d/"fake"))
        self.assertEqual(core.get_pdf_page_count(str(bad)),0)
        self.assertEqual(list((self.d/"fake").rglob("*.png")),[])

    def test_bad_text_format_does_not_write(self):
        out=self.d/"bad.csv"
        with self.assertRaises(ValueError):core.pdf_to_text(self.a,str(out),"csv")
        self.assertFalse(out.exists())

    def test_nonfinite_quality_and_scale_rejected(self):
        out=self.d/"invalid.pdf"
        for q in (math.nan,math.inf,-1,2):
            with self.subTest(q=q):
                with self.assertRaises(ValueError):core.compress_pdf(self.a,str(out),q)
                self.assertFalse(out.exists())
        for scale in (0,-1,math.nan,math.inf):
            with self.subTest(scale=scale):
                with self.assertRaises(ValueError):core.pdf_to_images(self.a,str(self.d/"invalid-images"),scale=scale)
                self.assertFalse(list((self.d/"invalid-images").rglob("*.png")))

    def test_rotated_pages_watermark_corner_is_visual_corner(self):
        for rotation in (0,90,180,270):
            with self.subTest(rotation=rotation):
                source=make_pdf(self.d/f"r{rotation}.pdf",["DATA"],size=(400,300),rotation=rotation)
                out=self.d/f"marked-{rotation}.pdf"
                core.add_watermark(source,str(out),text="QAMARK",font_size=22,rotation=0,position="top-left")
                with fitz.open(out) as doc:
                    page=doc[0];boxes=page.search_for("QAMARK")
                    self.assertTrue(boxes,"missing watermark")
                    box=boxes[0]*page.rotation_matrix
                    self.assertTrue(page.rect.contains(box),(rotation,box,page.rect))
                    self.assertLess((box.x0+box.x1)/2,page.rect.width/2)
                    self.assertLess((box.y0+box.y1)/2,page.rect.height/2)

    def test_render_failure_keeps_existing_page_file(self):
        target=self.d/"existing"
        target.mkdir();folder=target/"a";folder.mkdir()
        old=folder/"a_2.png"
        with Image.new("RGB",(10,10),"green") as im: im.save(old)
        old_hash=sha(old)
        original=core._save_page_image
        def failure(page,*args):
            if page.number==1:raise OSError("synthetic second page failure")
            return original(page,*args)
        with patch("core._save_page_image",side_effect=failure):
            with self.assertRaises(OSError):core.pdf_to_images(self.a,str(target),scale=1)
        self.assertEqual(sha(old),old_hash)
        self.assertFalse((folder/"a_1.png").exists())
        self.assertFalse(list(self.d.rglob(".pdftoolbox-*")))

    def test_independent_simultaneous_processes_preserve_distinct_results(self):
        worker="import sys,core;core.compress_pdf(sys.argv[1],sys.argv[2],0.6);core.pdf_to_text(sys.argv[2],sys.argv[3])"
        children=[]
        try:
            for i in range(6):
                source=make_pdf(self.d/f"job{i}.pdf",[f"JOB-{i}"]*6,size=(160,100))
                output=self.d/f"job{i}-out.pdf";text=self.d/f"job{i}.txt"
                children.append((i,output,text,subprocess.Popen([sys.executable,"-B","-c",worker,source,str(output),str(text)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))))
            for i,p,t,process in children:
                out,err=process.communicate(timeout=60)
                self.assertEqual(process.returncode,0,err.decode(errors="replace"))
                self.assertEqual(texts(p),[f"JOB-{i}"]*6)
                self.assertIn(f"JOB-{i}",t.read_text(encoding="utf8"))
        finally:
            for *_,process in children:
                if process.poll() is None:process.kill();process.communicate()
        self.assertFalse(list(self.d.rglob(".pdftoolbox-*")))

    def test_two_processes_same_image_destination_never_mix(self):
        da=self.d/"alpha";db=self.d/"beta";da.mkdir();db.mkdir()
        a=make_pdf(da/"same.pdf",["A1","A2"],size=(120,100),color=(1,0,0))
        b=make_pdf(db/"same.pdf",["B1","B2"],size=(120,100),color=(0,0,1))
        output=self.d/"shared"; marker=self.d/"ready";released=self.d/"release"
        worker=r"""
import core,sys,time
from pathlib import Path
source,output,mark,release,mode=sys.argv[1:]
old=core._save_page_image
if mode=='A':
 def hold(page,*args):
  if page.number==1:
   Path(mark).write_text('ready')
   until=time.monotonic()+30
   while not Path(release).exists() and time.monotonic()<until: time.sleep(.02)
   if not Path(release).exists(): raise TimeoutError('barrier')
  return old(page,*args)
 core._save_page_image=hold
core.pdf_to_images(source,output,scale=1)
"""
        def launch(src,mode):return subprocess.Popen([sys.executable,"-B","-c",worker,src,str(output),str(marker),str(released),mode],stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        pa=launch(a,"A");pb=None
        try:
            end=time.monotonic()+15
            while not marker.exists() and time.monotonic()<end:time.sleep(.02)
            self.assertTrue(marker.exists(),"first process did not reach barrier")
            pb=launch(b,"B")
            bo,be=pb.communicate(timeout=15)
            released.write_text("go")
            ao,ae=pa.communicate(timeout=20)
            self.assertEqual(pa.returncode,0,ae.decode(errors="replace"))
            colors=[]
            for file in sorted((output/"same").glob("*.png")):
                with Image.open(file) as image:colors.append(image.getpixel((80,80)))
            self.assertEqual(len(colors),2)
            self.assertTrue(colors[0]==colors[1],f"interleaved images: {colors}")
            if pb.returncode!=0:self.assertTrue(be,"collision rejection must report error")
        finally:
            released.touch()
            for p in (pa,pb):
                if p is not None and p.poll() is None:p.kill();p.communicate()

    def test_source_removal_after_selection_does_not_crash_ui(self):
        import tkinter as tk
        from main import PDFToolboxApp
        root=tk.Tk();root.attributes("-alpha",0);root.geometry("900x800")
        errors=[];root.report_callback_exception=lambda k,v,t:errors.append(v)
        try:
            app=PDFToolboxApp(root)
            with patch("main.filedialog.askopenfilenames",return_value=(self.a,self.b)):
                app._on_add_files()
            Path(self.a).unlink()
            app._on_tool_select("security");root.update()
            self.assertFalse(errors,errors)
            app._on_tool_select("compress");root.update()
            self.assertFalse(errors,errors)
        finally:
            if root.winfo_exists():root.destroy()


    def test_source_version_is_consistent_when_replaced_during_render(self):
        source=make_pdf(self.d/"version.pdf",["OLD"]*6,size=(120,100),color=(1,0,0))
        newer=make_pdf(self.d/"new.pdf",["NEW"]*6,size=(120,100),color=(0,0,1))
        original_render=core._render_parallel
        def replace_source_then_render(*args):
            os.replace(newer,source)
            return original_render(*args)
        with patch("core._render_parallel",side_effect=replace_source_then_render):
            paths=core.pdf_to_images_parallel(source,str(self.d/"versioned"),scale=1,max_workers=2)
        self.assertEqual(len(paths),6)
        for path in paths:
            with Image.open(path) as image:self.assertEqual(image.getpixel((80,80)),(255,0,0))
        self.assertEqual(texts(source),["NEW"]*6)

    def test_failure_during_final_publish_restores_all_existing_files(self):
        folder=self.d/"output"/"a";folder.mkdir(parents=True)
        before={}
        for i in (1,2):
            path=folder/f"a_{i}.png"
            with Image.new("RGB",(12,12),"green") as im:im.save(path)
            before[path]=sha(path)
        original=os.replace
        def interrupt(source,destination):
            if Path(destination)==folder/"a_2.png":raise PermissionError("synthetic final destination lock")
            return original(source,destination)
        with patch("core.os.replace",side_effect=interrupt):
            with self.assertRaises(PermissionError):core.pdf_to_images(self.a,str(folder.parent),scale=1)
        self.assertEqual({p:sha(p) for p in before},before)
        self.assertFalse(list(folder.parent.rglob(".pdftoolbox-stage-*")))

    def test_simultaneous_different_pdf_tools_same_destination(self):
        ready=self.d/"ready-file";release=self.d/"release-file";output=self.d/"shared.pdf"
        worker=r"""
import core,sys,time,os
from pathlib import Path
src,dst,ready,release,mode=sys.argv[1:]
old=os.replace
if mode=='A':
 def hold(a,b):
  if os.path.normcase(os.path.abspath(b))==os.path.normcase(os.path.abspath(dst)):
   Path(ready).write_text('ready')
   until=time.monotonic()+25
   while not Path(release).exists() and time.monotonic()<until:time.sleep(.02)
   if not Path(release).exists():raise TimeoutError('barrier')
  return old(a,b)
 os.replace=hold
 core.compress_pdf(src,dst)
else:
 core.add_watermark(src,dst,text='B MARK')
"""
        def launch(src,mode):
            return subprocess.Popen([sys.executable,"-B","-c",worker,src,str(output),str(ready),str(release),mode],stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        pa=launch(self.a,"A");pb=None
        try:
            end=time.monotonic()+15
            while not ready.exists() and time.monotonic()<end:time.sleep(.02)
            self.assertTrue(ready.exists())
            pb=launch(self.b,"B");_,be=pb.communicate(timeout=10)
            self.assertNotEqual(pb.returncode,0,"overlapping writer must surface conflict")
            self.assertTrue(be)
            release.touch()
            _,ae=pa.communicate(timeout=15)
            self.assertEqual(pa.returncode,0,ae.decode(errors="replace"))
            self.assertEqual(texts(output),["A-001","A-002"])
            # Sequential explicit overwrite remains possible.
            core.add_watermark(self.b,str(output),text="B MARK")
            self.assertIn("B-001",texts(output)[0]);self.assertIn("B MARK",texts(output)[0])
        finally:
            release.touch()
            for p in (pa,pb):
                if p and p.poll() is None:p.kill();p.communicate()

    def test_gui_encrypt_wrong_password_then_correct_retry(self):
        import tkinter as tk
        from main import PDFToolboxApp
        root=tk.Tk();root.attributes("-alpha",0);root.geometry("900x800")
        errors=[];root.report_callback_exception=lambda k,v,t:errors.append(v)
        app=PDFToolboxApp(root)
        try:
            with patch("main.filedialog.askopenfilenames",return_value=(self.a,)):
                app._on_add_files()
            app._on_tool_select("security");app.sec_mode.set("encrypt");app._switch_security_mode()
            app.sec_enc_pw.insert(0,"fixture-test");app.sec_enc_confirm.insert(0,"mismatch")
            with patch("main.messagebox.showwarning") as warning,patch("main.filedialog.asksaveasfilename") as dialog:
                app._do_security();warning.assert_called_once();dialog.assert_not_called()
            app.sec_enc_confirm.delete(0,"end");app.sec_enc_confirm.insert(0,"fixture-test")
            e=self.d/"gui-encrypted.pdf"
            def wait():
                deadline=time.monotonic()+10
                while app.processing and time.monotonic()<deadline:
                    root.update();time.sleep(.01)
                self.assertFalse(app.processing);root.update();self.assertFalse(errors)
            with patch("main.filedialog.asksaveasfilename",return_value=str(e)):app._do_security()
            wait();self.assertTrue(core.is_pdf_encrypted(str(e)))
            app._on_clear_files()
            with patch("main.filedialog.askopenfilenames",return_value=(str(e),)):app._on_add_files()
            app._on_tool_select("security");app.sec_pw_var.set("wrong")
            out=self.d/"gui-plain.pdf"
            with patch("main.filedialog.asksaveasfilename",return_value=str(out)):app._do_security()
            wait();self.assertFalse(out.exists())
            app.sec_pw_var.set("fixture-test")
            with patch("main.filedialog.asksaveasfilename",return_value=str(out)):app._do_security()
            wait();self.assertEqual(texts(out),["A-001","A-002"])
        finally:
            if root.winfo_exists():app._on_close()



    def test_high_resolution_maximum_ui_scale_and_page_identity(self):
        source=self.d/"high-resolution.pdf"
        with fitz.open() as doc:
            for i in range(8):
                page=doc.new_page(width=600,height=800)
                color=(1,0,0) if i%2==0 else (0,0,1)
                page.draw_rect(page.rect,fill=color,color=color)
            doc.save(source)
        start=time.monotonic()
        paths=core.pdf_to_images_parallel(str(source),str(self.d/"resolution"),scale=4,format="png",max_workers=4)
        self.assertEqual(len(paths),8)
        for i,path in enumerate(paths):
            with Image.open(path) as image:
                self.assertEqual(image.size,(2400,3200))
                self.assertEqual(image.getpixel((1200,1600)),(255,0,0) if i%2==0 else (0,0,255))
        print(f"QA_METRIC high_res_pages=8 resolution=2400x3200 elapsed_s={time.monotonic()-start:.3f}",flush=True)

    def test_filename_same_as_internal_backup_directory(self):
        source=make_pdf(self.d/".backups.pdf",["ONE","TWO"],size=(120,100))
        paths=core.pdf_to_images(source,str(self.d/"backup-name"),scale=1)
        self.assertEqual(len(paths),2)
        self.assertEqual([Path(path).name for path in paths],[".backups_1.png",".backups_2.png"])
        self.assertTrue(all(Path(path).is_file() for path in paths))

    @unittest.skipUnless(os.name=="nt","Windows case-insensitive filesystem test")
    def test_same_windows_source_different_case_not_duplicate(self):
        from selection import FileSelection
        selection=FileSelection()
        selection.add([self.a,self.a.upper()])
        self.assertEqual(selection.paths,[self.a])


if __name__=="__main__":
    unittest.main()

