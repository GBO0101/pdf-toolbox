"""Bounded synthetic soak; run manually on disposable data."""
import argparse, ctypes, json, os, tempfile, time
from pathlib import Path
import pymupdf as fitz
import core
from PIL import Image

def get_rss():
    if os.name != "nt":return None
    class Counters(ctypes.Structure):
        _fields_=[("cb",ctypes.c_uint32),("PageFaultCount",ctypes.c_uint32)]+[(name,ctypes.c_size_t) for name in ("PeakWorkingSetSize","WorkingSetSize","QuotaPeakPagedPoolUsage","QuotaPagedPoolUsage","QuotaPeakNonPagedPoolUsage","QuotaNonPagedPoolUsage","PagefileUsage","PeakPagefileUsage")]
    c=Counters();c.cb=ctypes.sizeof(c)
    psapi=ctypes.WinDLL("psapi",use_last_error=True)
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.GetCurrentProcess.restype=ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes=(ctypes.c_void_p,ctypes.POINTER(Counters),ctypes.c_uint32)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(c),c.cb):return None
    return round(c.WorkingSetSize/1048576,2)

def run(seconds):
    with tempfile.TemporaryDirectory(prefix="pdf-qa-soak-") as temp:
        p=Path(temp)
        sources=[]
        for i in range(2):
            src=p/f"source{i}.pdf"
            with fitz.open() as doc:
                for j in range(3):
                    page=doc.new_page(width=300,height=240)
                    page.insert_text((20,40),f"SOAK-{i}-{j}")
                doc.save(src)
            sources.append(str(src))
        expected=[f"SOAK-{i}-{j}" for i in range(2) for j in range(3)]
        start=time.monotonic();deadline=start+seconds;count=0;times=[];memory=[get_rss()];images_count=0
        while time.monotonic()<deadline:
            t=time.monotonic()
            merged=p/"merged.pdf"; compressed=p/"compressed.pdf";marked=p/"marked.pdf";locked=p/"locked.pdf";plain=p/"plain.pdf";text=p/"text.txt"
            core.merge_pdfs(sources,str(merged))
            core.compress_pdf(str(merged),str(compressed),0.6)
            core.add_watermark(str(compressed),str(marked),text="QA",font_size=14,rotation=0)
            core.pdf_to_text(str(marked),str(text))
            content=text.read_text(encoding="utf8")
            assert all(content.count(v)==1 for v in expected)
            if count%5==0:
                core.encrypt_pdf(str(marked),str(locked),"qa-fixture")
                core.unlock_pdf(str(locked),str(plain),"qa-fixture")
                with fitz.open(plain) as doc:
                    assert len(doc)==6 and all(v in doc[i].get_text() for i,v in enumerate(expected))
                images=core.pdf_to_images(str(plain),str(p/"images"),scale=2)
                assert len(images)==6
                for target in images:
                    with Image.open(target) as im:assert im.size==(600,480)
                images_count+=len(images)
            assert not list(p.rglob(".pdftoolbox-*"))
            count+=1;times.append(time.monotonic()-t)
            if count%20==0:memory.append(get_rss())
            if len(times)>10000:break
        elapsed=time.monotonic()-start
        memory.append(get_rss())
        valid=[v for v in memory if v is not None]
        times.sort()
        print(json.dumps({"case":"bounded_soak","seconds":round(elapsed,3),"chains":count,"images":images_count,"p50_s":round(times[len(times)//2],4),"p95_s":round(times[min(len(times)-1,int(len(times)*.95))],4),"rss_start_mib":valid[0] if valid else None,"rss_end_mib":valid[-1] if valid else None,"rss_sample_peak_mib":max(valid) if valid else None,"temporary_leaks":False,"pass":True}),flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--seconds",type=int,default=45,choices=range(1,121))
    run(parser.parse_args().seconds)

