"""PDF 處理；GUI 與 Office COM 生命週期由其他模組負責。"""

import math
import os
import shutil
import tempfile
from contextlib import contextmanager
from multiprocessing import Pool, cpu_count
from typing import List, Tuple

import pymupdf as fitz
from PIL import Image

from office import word_to_pdf
from file_output import atomic_output as _atomic_output, output_guard


def _encrypted(pdf):
    return bool(pdf.is_encrypted or (pdf.metadata or {}).get("encryption"))


@contextmanager
def _open_pdf(path, allow_encrypted=False):
    with fitz.open(path) as pdf:
        if not pdf.is_pdf:
            raise ValueError("來源不是有效的 PDF")
        if not allow_encrypted and _encrypted(pdf):
            raise ValueError("此 PDF 已加密，請先使用安全性工具解鎖")
        yield pdf


def hex_to_rgb(hex_color: str) -> Tuple[float, float, float]:
    value = hex_color.lstrip("#")
    if len(value) != 6:
        raise ValueError("顏色必須是六位十六進制")
    return tuple(int(value[index:index + 2], 16) / 255.0 for index in (0, 2, 4))


def merge_pdfs(file_paths: List[str], output_path: str) -> str:
    if len(file_paths) < 2:
        raise ValueError("請至少選擇 2 個 PDF 文件")
    with _atomic_output(output_path) as temporary:
        with fitz.open() as result:
            for path in file_paths:
                with _open_pdf(path) as pdf:
                    result.insert_pdf(pdf)
            result.save(temporary, garbage=4, deflate=True)
    return output_path


def compress_pdf(input_path: str, output_path: str, quality: float = 0.7) -> str:
    """清除 metadata，依程度調整 PDF 清理及 deflate 參數。"""
    if not math.isfinite(quality) or not 0 <= quality <= 1:
        raise ValueError("壓縮品質必須介於 0 與 1")
    garbage = 4 if quality <= 0.3 else 3 if quality <= 0.6 else 1
    options = {"garbage": garbage, "deflate": True}
    if quality <= 0.6:
        options["clean"] = True
    with _atomic_output(output_path) as temporary:
        with _open_pdf(input_path) as pdf:
            pdf.del_xml_metadata()
            pdf.set_metadata({})
            pdf.save(temporary, **options)
    return output_path


def add_watermark(
    input_path: str,
    output_path: str,
    text: str = "CONFIDENTIAL",
    font_size: int = 48,
    color: str = "#CCCCCC",
    opacity: float = 0.4,
    rotation: int = -30,
    position: str = "center",
) -> str:
    """文字浮水印，支援任意角度及繁體中文。"""
    if not math.isfinite(font_size) or font_size <= 0:
        raise ValueError("字型大小必須大於 0")
    if not math.isfinite(opacity) or not 0 <= opacity <= 1:
        raise ValueError("透明度必須介於 0 與 1")
    if not math.isfinite(rotation):
        raise ValueError("旋轉角度必須為有限數值")
    if position not in ("center", "top-left", "top-right", "bottom-left", "bottom-right", "tile"):
        raise ValueError("不支援的浮水印位置")
    rgb = hex_to_rgb(color)
    fontname = "china-t" if any(ord(char) > 127 for char in text) else "helv"
    font = fitz.Font(fontname=fontname)
    local = fitz.Rect(0, -font.ascender * font_size,
                      font.text_length(text, fontsize=font_size),
                      -font.descender * font_size)
    # morph 與頁面座標的 Y 軸方向不同。
    bounds = local * fitz.Matrix(-rotation)
    with _atomic_output(output_path) as temporary:
        with _open_pdf(input_path) as pdf:
            for page in pdf:
                width, height = page.rect.width, page.rect.height
                matrix = fitz.Matrix(rotation + page.rotation)
                if position == "tile":
                    positions = (
                        (x, y)
                        for y in range(0, int(height) + font_size * 4, font_size * 4)
                        for x in range(0, int(width) + font_size * 5, font_size * 5))
                else:
                    positions = (_calc_position(
                        position, width, height, bounds.width, bounds.height, font_size),)
                for x, y in positions:
                    anchor = fitz.Point(x - bounds.x0, y - bounds.y0) * page.derotation_matrix
                    page.insert_text(
                        anchor, text, fontname=fontname, fontsize=font_size,
                        color=rgb, morph=(anchor, matrix), overlay=True,
                        stroke_opacity=opacity, fill_opacity=opacity)
            pdf.save(temporary, garbage=4, deflate=True)
    return output_path


def _calc_position(position, page_w, page_h, text_w, text_h, font_size):
    """旋轉後文字邊界的左上座標。"""
    margin = 40
    positions = {
        "top-left": (margin, margin),
        "top-right": (page_w - margin - text_w, margin),
        "bottom-left": (margin, page_h - margin - text_h),
        "bottom-right": (page_w - margin - text_w, page_h - margin - text_h),
        "center": ((page_w - text_w) / 2, (page_h - text_h) / 2),
    }
    return positions.get(position, positions["center"])


def _save_page_image(page, output_dir, format, quality, scale):
    """序列與多進程共用單頁渲染及編碼。"""
    if format not in ("png", "jpeg", "webp"):
        raise ValueError("不支援的圖片格式")
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale),
                            colorspace=fitz.csRGB, alpha=False)
    extension = "jpg" if format == "jpeg" else format
    name = os.path.splitext(os.path.basename(page.parent.name))[0]
    if len(page.parent) > 1:
        output_dir = os.path.join(output_dir, name)
        name += f"_{page.number + 1}"
    os.makedirs(output_dir, exist_ok=True)
    output = os.path.join(output_dir, f"{name}.{extension}")
    options = {"quality": quality} if format in ("jpeg", "webp") else {}
    with _atomic_output(output) as temporary:
        with Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples) as image:
            image.save(temporary, format=format.upper(), **options)
    return output


def _validate_image_options(format, quality, scale):
    if format not in ("png", "jpeg", "webp"):
        raise ValueError("不支援的圖片格式")
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("縮放必須為正的有限數值")
    if format != "png" and (not math.isfinite(quality) or not 1 <= quality <= 100):
        raise ValueError("圖片品質必須介於 1 與 100")


def _render_serial(input_path, output_dir, format, quality, scale, progress_callback):
    outputs = []
    with _open_pdf(input_path) as pdf:
        total = len(pdf)
        for page in pdf:
            outputs.append(_save_page_image(page, output_dir, format, quality, scale))
            if progress_callback:
                progress_callback(len(outputs), total)
    return outputs


def _render_page(args):
    input_path, page_num, output_dir, format, quality, scale = args
    try:
        with _open_pdf(input_path) as pdf:
            output = _save_page_image(pdf[page_num], output_dir, format, quality, scale)
        return page_num, output, None
    except Exception as error:
        return page_num, None, str(error)


def _render_parallel(input_path, output_dir, format, quality, scale, progress_callback, total, workers):
    args = [(input_path, page, output_dir, format, quality, scale)
            for page in range(total)]
    outputs = [None] * total
    with Pool(workers) as pool:
        for completed, (page, output, error) in enumerate(
                pool.imap_unordered(_render_page, args), 1):
            if error:
                raise RuntimeError(f"第 {page + 1} 頁渲染失敗: {error}")
            outputs[page] = output
            if progress_callback:
                progress_callback(completed, total)
    return outputs


class ImageRecoveryError(RuntimeError):
    pass


def _publish_images(paths, stage, output_dir):
    """Publish completed render; restore overwritten files on a normal I/O failure."""
    backups = tempfile.mkdtemp(prefix=".pdftoolbox-backup-", dir=stage)
    committed = []
    destinations = []
    try:
        for index, source in enumerate(paths):
            destination = os.path.join(output_dir, os.path.relpath(source, stage))
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            backup = None
            if os.path.exists(destination):
                backup = os.path.join(backups, str(index))
                shutil.copy2(destination, backup)
            os.replace(source, destination)
            committed.append((destination, backup))
            destinations.append(destination)
    except Exception:
        recovery_errors = []
        for destination, backup in reversed(committed):
            try:
                if backup is None:
                    os.unlink(destination)
                else:
                    os.replace(backup, destination)
            except OSError as error:
                recovery_errors.append(f"{destination}: {error}")
        if recovery_errors:
            raise ImageRecoveryError(f"圖片輸出回復失敗；備份保留於 {stage}: " + "; ".join(recovery_errors))
        raise
    return destinations


def _snapshot_input(input_path, stage):
    """Workers read one stable version, not a changing external source."""
    directory = os.path.join(stage, "source")
    os.makedirs(directory)
    snapshot = os.path.join(directory, os.path.basename(input_path))

    def signature(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)

    with open(input_path, "rb") as original, open(snapshot, "wb") as copied:
        before = signature(os.fstat(original.fileno()))
        shutil.copyfileobj(original, copied)
        after = signature(os.fstat(original.fileno()))
    if before != after or after != signature(os.stat(input_path)):
        raise RuntimeError("來源檔案在讀取期間已變更，請重新轉換")
    return snapshot


def _export_images(input_path, output_dir, format, quality, scale, progress_callback, max_workers):
    _validate_image_options(format, quality, scale)
    name = os.path.splitext(os.path.basename(input_path))[0]
    os.makedirs(output_dir, exist_ok=True)
    with output_guard(os.path.join(output_dir, name)):
        stage = tempfile.mkdtemp(prefix=".pdftoolbox-stage-", dir=output_dir)
        preserve_stage = False
        try:
            snapshot = _snapshot_input(input_path, stage)
            with _open_pdf(snapshot) as pdf:
                total = len(pdf)
            if total < 1:
                raise ValueError("PDF 沒有頁面")
            workers = min(cpu_count(), total) if max_workers <= 0 else min(max_workers, total)
            render_dir = os.path.join(stage, "rendered")
            os.makedirs(render_dir)
            if total <= 4 or workers <= 1:
                paths = _render_serial(snapshot, render_dir, format, quality, scale, progress_callback)
            else:
                paths = _render_parallel(snapshot, render_dir, format, quality, scale, progress_callback, total, workers)
            try:
                return _publish_images(paths, render_dir, output_dir)
            except ImageRecoveryError:
                preserve_stage = True
                raise
        finally:
            if not preserve_stage:
                shutil.rmtree(stage)


def pdf_to_images(input_path: str, output_dir: str, format: str = "png",
                  quality: int = 90, scale: int = 2, progress_callback=None) -> List[str]:
    return _export_images(input_path, output_dir, format, quality, scale, progress_callback, 1)


def pdf_to_images_parallel(input_path: str, output_dir: str, format: str = "png",
                           quality: int = 90, scale: int = 2, progress_callback=None,
                           max_workers: int = 0) -> List[str]:
    return _export_images(input_path, output_dir, format, quality, scale, progress_callback, max_workers)


def get_pdf_page_count(file_path: str) -> int:
    try:
        with _open_pdf(file_path, allow_encrypted=True) as pdf:
            return len(pdf)
    except Exception:
        return 0


def get_file_size_str(size_bytes: int) -> str:
    if size_bytes == 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB"]
    index, size = 0, float(size_bytes)
    while size >= 1024 and index < len(units) - 1:
        size /= 1024
        index += 1
    return f"{size:.1f} {units[index]}"


def is_word_file(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in (".docx", ".doc", ".docm", ".dotx", ".dot")


def pdf_to_text(input_path: str, output_path: str, format: str = "txt") -> str:
    """提取既有文字，維持頁碼標頭與 UTF-8 / DOCX 輸出。"""
    if format not in ("txt", "docx"):
        raise ValueError("不支援的文字輸出格式")
    if os.path.normcase(os.path.realpath(input_path)) == os.path.normcase(os.path.realpath(output_path)):
        raise ValueError("文字輸出不能覆寫來源 PDF")
    with _open_pdf(input_path) as pdf:
        parts = []
        for index, page in enumerate(pdf, 1):
            text = page.get_text("text")
            if text.strip():
                parts.append(f"=== 第 {index} 頁 ===\n{text}")
    with _atomic_output(output_path) as temporary:
        if format == "docx":
            try:
                from docx import Document
                from docx.shared import Pt
            except ImportError as error:
                raise RuntimeError("需安裝 python-docx：pip install python-docx") from error
            document = Document()
            style = document.styles["Normal"]
            style.font.name = "Microsoft JhengHei"
            style.font.size = Pt(11)
            for part in parts:
                for line in part.split("\n"):
                    paragraph = document.add_paragraph(line)
                    if line.startswith("=== 第"):
                        paragraph.runs[0].bold = True
                        paragraph.runs[0].font.size = Pt(12)
            document.save(temporary)
        else:
            with open(temporary, "w", encoding="utf-8") as output:
                output.write("\n\n".join(parts))
    return output_path


def is_pdf_encrypted(path: str) -> bool:
    try:
        with _open_pdf(path, allow_encrypted=True) as pdf:
            return _encrypted(pdf)
    except Exception:
        return False


def copy_pdf(input_path: str, output_path: str) -> str:
    """將未加密 PDF 另存；同路徑也先暫存再替換。"""
    with _atomic_output(output_path) as temporary:
        with _open_pdf(input_path) as pdf:
            pdf.save(temporary, encryption=fitz.PDF_ENCRYPT_NONE)
    return output_path


def unlock_pdf(input_path: str, output_path: str, password: str) -> str:
    with _atomic_output(output_path) as temporary:
        with _open_pdf(input_path, allow_encrypted=True) as pdf:
            if not _encrypted(pdf):
                raise ValueError("此 PDF 沒有上鎖，無需解鎖")
            if not password or not pdf.authenticate(password):
                raise ValueError("密碼錯誤，請重新輸入")
            pdf.save(temporary, encryption=fitz.PDF_ENCRYPT_NONE)
    return output_path


def encrypt_pdf(
    input_path: str, output_path: str, password: str, method: str = "aes-256"
) -> str:
    if not isinstance(password, str) or len(password) < 4:
        raise ValueError("密碼長度至少 4 個字元")
    if method not in ("aes-128", "aes-256"):
        raise ValueError("不支援的加密方式")
    encryption = fitz.PDF_ENCRYPT_AES_256 if method == "aes-256" else fitz.PDF_ENCRYPT_AES_128
    permissions = int(fitz.PDF_PERM_ACCESSIBILITY | fitz.PDF_PERM_PRINT | fitz.PDF_PERM_COPY)
    with _atomic_output(output_path) as temporary:
        with _open_pdf(input_path) as pdf:
            pdf.save(temporary, encryption=encryption, user_pw=password,
                     owner_pw=password, permissions=permissions)
    return output_path
