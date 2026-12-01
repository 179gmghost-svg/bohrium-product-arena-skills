#!/usr/bin/env python3
"""
ocr_engine.py - Scanned & garbled scientific PDF OCR preprocessing & confidence-auditing engine.

Pipeline:
  1. Render PDF page at 300 DPI using pypdfium2 (or pdftoppm fallback)
  2. Preprocess image via OpenCV / PIL: grayscale -> mild denoise -> deskew (small-angle projection/minAreaRect) -> adaptive binarization
  3. Run Tesseract OCR with TSV output to capture word-level bounding boxes and confidence scores
  4. Group words into reading-order lines/blocks and explicitly tag low-confidence tokens (conf < threshold)
     as uncertain rather than silently guessing.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def render_page_to_image(pdf_path: str, pdf_page: int, dpi: int = 300) -> Optional[Any]:
    """Render 1-based pdf_page to a PIL Image using pypdfium2 or pdftoppm."""
    from PIL import Image

    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(pdf_path)
        page = doc[pdf_page - 1]
        scale = dpi / 72.0
        bitmap = page.render(scale=scale)
        pil_img = bitmap.to_pil()
        doc.close()
        return pil_img
    except Exception:
        pass

    if shutil.which("pdftoppm"):
        with tempfile.TemporaryDirectory() as td:
            out_prefix = str(Path(td) / "page")
            cmd = [
                "pdftoppm",
                "-png",
                "-r",
                str(dpi),
                "-f",
                str(pdf_page),
                "-l",
                str(pdf_page),
                pdf_path,
                out_prefix,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode == 0:
                pngs = sorted(Path(td).glob("page*.png"))
                if pngs:
                    return Image.open(pngs[0]).copy()
    return None


def preprocess_for_ocr(pil_img: Any) -> Tuple[Any, Dict[str, Any]]:
    """
    Deskew + denoise + contrast enhance a scanned page image for cleaner OCR.
    Returns (processed_pil_image, preprocessing_metadata).
    """
    meta: Dict[str, Any] = {"deskew_angle_deg": 0.0, "method": "pil_basic"}
    try:
        import cv2
        import numpy as np
        from PIL import Image

        arr = np.array(pil_img.convert("L"))
        # Estimate skew angle using inverted Otsu threshold + minAreaRect on text pixels
        _, bw = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        coords = np.column_stack(np.where(bw > 0))
        angle = 0.0
        if len(coords) > 200:
            # Sample up to 20000 points for speed
            if len(coords) > 20000:
                step = len(coords) // 20000
                coords = coords[::step]
            rect = cv2.minAreaRect(coords[:, ::-1].astype(np.float32))
            raw_angle = rect[-1]
            if raw_angle < -45:
                angle = 90 + raw_angle
            elif raw_angle > 45:
                angle = raw_angle - 90
            else:
                angle = raw_angle
            # Only apply deskew for plausible scan tilt (0.3 to 8 degrees)
            if 0.3 <= abs(angle) <= 8.0:
                h, w = arr.shape
                M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
                arr = cv2.warpAffine(arr, M, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
                meta["deskew_angle_deg"] = round(float(angle), 2)

        # Mild median blur to suppress salt-and-pepper noise without eroding thin serifs
        denoised = cv2.medianBlur(arr, 3)
        # Adaptive / Otsu clean thresholding
        _, clean = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        meta["method"] = "opencv_deskew_otsu"
        return Image.fromarray(clean), meta
    except Exception as exc:
        meta["fallback_reason"] = str(exc)
        return pil_img.convert("L"), meta


def ocr_pdf_page(
    pdf_path: str,
    pdf_page: int,
    dpi: int = 300,
    lang: str = "eng",
    low_conf_threshold: int = 60,
    save_preview_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Perform OCR on a single PDF page and return structured blocks, plain text,
    mean confidence, and explicit low-confidence spans.
    """
    result: Dict[str, Any] = {
        "pdf_page": pdf_page,
        "status": "ok",
        "text": "",
        "blocks": [],
        "mean_confidence": 0.0,
        "low_confidence_tokens": [],
        "preprocessing": {},
        "warnings": [],
    }

    img = render_page_to_image(pdf_path, pdf_page, dpi=dpi)
    if img is None:
        result["status"] = "render_failed"
        result["warnings"].append("Unable to render PDF page (pypdfium2/pdftoppm unavailable).")
        return result

    if save_preview_path:
        Path(save_preview_path).parent.mkdir(parents=True, exist_ok=True)
        img.save(save_preview_path)

    proc_img, pre_meta = preprocess_for_ocr(img)
    result["preprocessing"] = pre_meta

    try:
        import pytesseract
        from pytesseract import Output

        # Auto-include chi_sim if installed and requested, else fallback to eng
        available_langs = set(pytesseract.get_languages(config=""))
        use_lang = lang if all(l in available_langs for l in lang.split("+")) else "eng"
        if use_lang != lang:
            result["warnings"].append(f"Requested OCR lang '{lang}' unavailable; fell back to '{use_lang}'.")

        data = pytesseract.image_to_data(proc_img, lang=use_lang, output_type=Output.DICT, config="--psm 6")
        n = len(data["text"])
        lines_map: Dict[Tuple[int, int, int], List[Dict[str, Any]]] = {}
        confs: List[float] = []
        low_tokens: List[Dict[str, Any]] = []

        scale = 72.0 / float(dpi)
        for i in range(n):
            txt = (data["text"][i] or "").strip()
            if not txt:
                continue
            try:
                conf = float(data["conf"][i])
            except Exception:
                conf = -1.0
            if conf >= 0:
                confs.append(conf)

            x0 = round(data["left"][i] * scale, 2)
            y0 = round(data["top"][i] * scale, 2)
            x1 = round((data["left"][i] + data["width"][i]) * scale, 2)
            y1 = round((data["top"][i] + data["height"][i]) * scale, 2)
            key = (int(data["block_num"][i]), int(data["par_num"][i]), int(data["line_num"][i]))

            tok = {"text": txt, "conf": round(conf, 1), "bbox": [x0, y0, x1, y1]}
            lines_map.setdefault(key, []).append(tok)
            if 0 <= conf < low_conf_threshold:
                low_tokens.append(tok)

        blocks: List[Dict[str, Any]] = []
        full_lines: List[str] = []
        for idx, (key, toks) in enumerate(sorted(lines_map.items()), start=1):
            line_text = " ".join(t["text"] for t in toks)
            line_confs = [t["conf"] for t in toks if t["conf"] >= 0]
            mean_c = round(sum(line_confs) / len(line_confs), 1) if line_confs else 0.0
            bbox = [
                min(t["bbox"][0] for t in toks),
                min(t["bbox"][1] for t in toks),
                max(t["bbox"][2] for t in toks),
                max(t["bbox"][3] for t in toks),
            ]
            blocks.append({
                "block_id": f"p{pdf_page}_ocr_{idx}",
                "pdf_page": pdf_page,
                "bbox": bbox,
                "text": line_text,
                "extraction_method": "tesseract_ocr",
                "confidence": round(mean_c / 100.0, 3),
                "has_low_confidence": any(t["conf"] < low_conf_threshold for t in toks),
            })
            full_lines.append(line_text)

        result["blocks"] = blocks
        result["text"] = "\n".join(full_lines)
        result["mean_confidence"] = round(sum(confs) / len(confs), 2) if confs else 0.0
        result["low_confidence_tokens"] = low_tokens[:50]
        if result["mean_confidence"] < 70.0:
            result["warnings"].append(
                f"Low overall OCR confidence on page {pdf_page} ({result['mean_confidence']}%). Manual/visual inspection recommended."
            )
    except Exception as exc:
        result["status"] = "ocr_failed"
        result["warnings"].append(f"OCR execution error: {exc}")

    return result
