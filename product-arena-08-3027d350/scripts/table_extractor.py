#!/usr/bin/env python3
"""
table_extractor.py - Scientific PDF complex table extraction & reconstruction engine (v2).

Handles:
  1. Bordered / lattice tables (including multi-level headers & merged cells via pdfplumber cell boxes)
  2. Borderless academic three-line tables (三线表: top rule, header rule, bottom rule without vertical lines),
     cleanly excluding rules that belong to already-detected lattice tables.
  3. Caption binding (Table N / Tab. N / 表 N) above or below the table bbox
  4. Cross-page continued table detection & merging ("Table N (continued)" / "续表" / matching header schema)
  5. Outputs Markdown, HTML (preserving colspan/rowspan), and structured JSON with cell coordinates & evidence bbox.
"""

import html
import re
from typing import Any, Dict, List, Optional, Tuple


CAPTION_RE = re.compile(
    r"^\s*(?:Table|TABLE|Tab\.?|表)\s*([S]?\d+(?:\.\d+)?[a-zA-Z]?)\s*([(\[（]?(?:cont(?:inued|\.)?|续表?)[)\]）]?)?[\s.:：—–\-]",
    re.IGNORECASE,
)


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _group_words_into_lines(words: List[Dict[str, Any]], y_tol: float = 3.5) -> List[List[Dict[str, Any]]]:
    if not words:
        return []
    sw = sorted(words, key=lambda w: (round(w["top"], 1), w["x0"]))
    lines: List[List[Dict[str, Any]]] = []
    cur = [sw[0]]
    cy = sw[0]["top"]
    for w in sw[1:]:
        if abs(w["top"] - cy) <= y_tol:
            cur.append(w)
        else:
            lines.append(sorted(cur, key=lambda x: x["x0"]))
            cur = [w]
            cy = w["top"]
    if cur:
        lines.append(sorted(cur, key=lambda x: x["x0"]))
    return lines


def _extract_three_line_tables(page: Any, existing_bboxes: List[Tuple[float, float, float, float]]) -> List[Dict[str, Any]]:
    pw = float(page.width or 612)
    ph = float(page.height or 792)

    def _rule_inside_existing(y: float, x0: float, x1: float) -> bool:
        for ex0, ey0, ex1, ey1 in existing_bboxes:
            if (ey0 - 4.0) <= y <= (ey1 + 4.0) and x1 >= ex0 + 10 and x0 <= ex1 - 10:
                return True
        return False

    h_rules: List[Tuple[float, float, float]] = []
    for ln in (page.lines or []):
        if abs(ln["top"] - ln["bottom"]) <= 3.0 and (ln["x1"] - ln["x0"]) >= pw * 0.35:
            y = (ln["top"] + ln["bottom"]) / 2.0
            if 0.06 * ph <= y <= 0.94 * ph and not _rule_inside_existing(y, float(ln["x0"]), float(ln["x1"])):
                h_rules.append((y, float(ln["x0"]), float(ln["x1"])))
    for rc in (page.rects or []):
        if abs(rc["bottom"] - rc["top"]) <= 3.0 and (rc["x1"] - rc["x0"]) >= pw * 0.35:
            y = (rc["top"] + rc["bottom"]) / 2.0
            if 0.06 * ph <= y <= 0.94 * ph and not _rule_inside_existing(y, float(rc["x0"]), float(rc["x1"])):
                h_rules.append((y, float(rc["x0"]), float(rc["x1"])))

    h_rules.sort(key=lambda r: r[0])
    dedup: List[Tuple[float, float, float]] = []
    for r in h_rules:
        if not dedup or abs(r[0] - dedup[-1][0]) > 3.5:
            dedup.append(r)

    tables: List[Dict[str, Any]] = []
    used = set()
    i = 0
    while i + 2 < len(dedup):
        if i in used:
            i += 1
            continue
        r_top, r_mid, r_bot = dedup[i], dedup[i + 1], dedup[i + 2]
        x0 = min(r_top[1], r_mid[1], r_bot[1])
        x1 = max(r_top[2], r_mid[2], r_bot[2])
        header_h = r_mid[0] - r_top[0]
        body_h = r_bot[0] - r_mid[0]
        if 8.0 <= header_h <= 80.0 and 12.0 <= body_h <= ph * 0.8:
            if abs(r_top[1] - r_bot[1]) <= 25.0 and abs(r_top[2] - r_bot[2]) <= 25.0:
                bbox = (round(x0, 2), round(r_top[0], 2), round(x1, 2), round(r_bot[0], 2))
                cropped = page.crop((max(0, x0 - 2), max(0, r_top[0] - 2), min(pw, x1 + 2), min(ph, r_bot[0] + 2)))
                words = cropped.extract_words(keep_blank_chars=False, use_text_flow=False) or []
                lines = _group_words_into_lines(words, y_tol=4.0)
                if len(lines) >= 2:
                    grid = _reconstruct_borderless_grid(lines, x0, x1)
                    if grid and len(grid[0]) >= 2:
                        header_rows = sum(1 for ln in lines if ln[0]["bottom"] <= r_mid[0] + 3.0)
                        tables.append({
                            "bbox": list(bbox),
                            "method": "three_line_rule_projection",
                            "header_row_count": max(1, header_rows),
                            "grid": grid,
                            "cells": _grid_to_cells(grid),
                        })
                        used.update({i, i + 1, i + 2})
                        i += 3
                        continue
        i += 1
    return tables


def _reconstruct_borderless_grid(lines: List[List[Dict[str, Any]]], x0: float, x1: float) -> List[List[str]]:
    width = max(1.0, x1 - x0)
    bins = max(40, int(width / 2.0))
    occ = [0] * bins
    for ln in lines:
        for w in ln:
            b0 = max(0, min(bins - 1, int((w["x0"] - x0) / width * bins)))
            b1 = max(0, min(bins - 1, int((w["x1"] - x0) / width * bins)))
            for b in range(b0, b1 + 1):
                occ[b] += 1

    col_bounds: List[Tuple[float, float]] = []
    in_col = False
    c_start = 0
    for b in range(bins):
        if occ[b] > 0:
            if not in_col:
                in_col = True
                c_start = b
        else:
            if in_col:
                in_col = False
                col_bounds.append((x0 + c_start / bins * width, x0 + b / bins * width))
    if in_col:
        col_bounds.append((x0 + c_start / bins * width, x1))

    merged_cols: List[Tuple[float, float]] = []
    for cb in col_bounds:
        if not merged_cols:
            merged_cols.append(cb)
        else:
            prev = merged_cols[-1]
            if (cb[0] - prev[1]) < 7.5:
                merged_cols[-1] = (prev[0], cb[1])
            else:
                merged_cols.append(cb)

    if len(merged_cols) < 2:
        return []

    grid: List[List[str]] = []
    for ln in lines:
        row_cells = ["" for _ in merged_cols]
        for w in ln:
            wx_mid = (w["x0"] + w["x1"]) / 2.0
            best_c = min(
                range(len(merged_cols)),
                key=lambda ci: 0.0
                if merged_cols[ci][0] <= wx_mid <= merged_cols[ci][1]
                else min(abs(wx_mid - merged_cols[ci][0]), abs(wx_mid - merged_cols[ci][1])),
            )
            row_cells[best_c] = (row_cells[best_c] + " " + w["text"]).strip()
        grid.append(row_cells)
    return grid


def _grid_to_cells(grid: List[List[str]]) -> List[Dict[str, Any]]:
    cells: List[Dict[str, Any]] = []
    if not grid:
        return cells
    nrows = len(grid)
    ncols = max(len(r) for r in grid)
    norm = [r + [""] * (ncols - len(r)) for r in grid]
    for r in range(nrows):
        for c in range(ncols):
            cells.append({
                "row": r,
                "col": c,
                "rowspan": 1,
                "colspan": 1,
                "text": norm[r][c],
            })
    return cells


def _extract_lattice_cells_with_spans(page: Any, table_obj: Any) -> Tuple[List[List[str]], List[Dict[str, Any]]]:
    raw_grid = table_obj.extract() or []
    clean_grid = [[_clean_cell(c) for c in row] for row in raw_grid if row]
    if not clean_grid:
        return [], []

    cell_boxes = getattr(table_obj, "cells", None) or []
    if not cell_boxes:
        return clean_grid, _grid_to_cells(clean_grid)

    def _cluster_coords(vals: List[float], tol: float = 3.0) -> List[float]:
        s = sorted(vals)
        out: List[float] = []
        for v in s:
            if not out or abs(v - out[-1]) > tol:
                out.append(v)
        return out

    xs = _cluster_coords([b[0] for b in cell_boxes] + [b[2] for b in cell_boxes])
    ys = _cluster_coords([b[1] for b in cell_boxes] + [b[3] for b in cell_boxes])
    if len(xs) < 2 or len(ys) < 2:
        return clean_grid, _grid_to_cells(clean_grid)

    def _nearest_idx(arr: List[float], val: float) -> int:
        return min(range(len(arr)), key=lambda i: abs(arr[i] - val))

    cells: List[Dict[str, Any]] = []
    seen = set()
    for bx0, by0, bx1, by1 in cell_boxes:
        c0 = _nearest_idx(xs, bx0)
        c1 = _nearest_idx(xs, bx1)
        r0 = _nearest_idx(ys, by0)
        r1 = _nearest_idx(ys, by1)
        if c1 <= c0 or r1 <= r0 or (r0, c0) in seen:
            continue
        seen.add((r0, c0))
        try:
            txt = _clean_cell(page.crop((bx0, by0, bx1, by1)).extract_text())
        except Exception:
            txt = clean_grid[r0][c0] if r0 < len(clean_grid) and c0 < len(clean_grid[r0]) else ""
        cells.append({
            "row": r0,
            "col": c0,
            "rowspan": r1 - r0,
            "colspan": c1 - c0,
            "bbox": [round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)],
            "text": txt,
        })

    cells.sort(key=lambda x: (x["row"], x["col"]))
    return clean_grid, cells


def _cells_to_html(cells: List[Dict[str, Any]], header_rows: int = 1) -> str:
    if not cells:
        return ""
    by_row: Dict[int, List[Dict[str, Any]]] = {}
    for cell in cells:
        by_row.setdefault(cell["row"], []).append(cell)
    lines = ["<table>"]
    for r_idx in sorted(by_row.keys()):
        tag = "th" if r_idx < header_rows else "td"
        row_html = []
        for c in sorted(by_row[r_idx], key=lambda x: x["col"]):
            attrs = ""
            if c.get("rowspan", 1) > 1:
                attrs += f' rowspan="{c["rowspan"]}"'
            if c.get("colspan", 1) > 1:
                attrs += f' colspan="{c["colspan"]}"'
            row_html.append(f"<{tag}{attrs}>{html.escape(c['text'])}</{tag}>")
        lines.append("  <tr>" + "".join(row_html) + "</tr>")
    lines.append("</table>")
    return "\n".join(lines)


def _grid_to_markdown(grid: List[List[str]]) -> str:
    if not grid:
        return ""
    ncols = max(len(r) for r in grid)
    norm = [r + [""] * (ncols - len(r)) for r in grid]
    esc = [[c.replace("|", "\\|") for c in r] for r in norm]
    out = [
        "| " + " | ".join(esc[0]) + " |",
        "| " + " | ".join(["---"] * ncols) + " |",
    ]
    for r in esc[1:]:
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out)


def _find_caption_for_table(page_words: List[Dict[str, Any]], bbox: List[float]) -> Tuple[Optional[str], Optional[str], bool]:
    lines = _group_words_into_lines(page_words, y_tol=3.5)
    x0, y0, x1, y1 = bbox
    candidates: List[Tuple[float, str]] = []
    for ln in lines:
        ly0 = min(w["top"] for w in ln)
        ly1 = max(w["bottom"] for w in ln)
        txt = " ".join(w["text"] for w in ln).strip()
        if not CAPTION_RE.match(txt):
            continue
        if 0 <= (y0 - ly1) <= 45:
            candidates.append((y0 - ly1, txt))
        elif 0 <= (ly0 - y1) <= 35:
            candidates.append((ly0 - y1 + 10.0, txt))
    if not candidates:
        return None, None, False
    candidates.sort(key=lambda x: x[0])
    cap = candidates[0][1]
    m = CAPTION_RE.match(cap)
    t_num = m.group(1) if m else None
    is_cont = bool(m and m.group(2)) or bool(re.search(r"\(?\bcont(?:inued|\.)?\b\)?|续表", cap, re.IGNORECASE))
    return cap, t_num, is_cont


def extract_tables_from_pdf(pdf: Any, page_indices: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    raw_tables: List[Dict[str, Any]] = []
    indices = page_indices if page_indices is not None else list(range(len(pdf.pages)))

    for p_idx in indices:
        page = pdf.pages[p_idx]
        words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
        found_bboxes: List[Tuple[float, float, float, float]] = []

        try:
            lattice_objs = page.find_tables(table_settings={"vertical_strategy": "lines", "horizontal_strategy": "lines"}) or []
        except Exception:
            lattice_objs = []

        for tobj in lattice_objs:
            bbox = [round(float(v), 2) for v in tobj.bbox]
            grid, cells = _extract_lattice_cells_with_spans(page, tobj)
            if len(grid) >= 2 and max(len(r) for r in grid) >= 2:
                found_bboxes.append(tuple(bbox))
                has_merged = any(c["rowspan"] > 1 or c["colspan"] > 1 for c in cells)
                header_rows = 2 if any(c["row"] == 0 and c["colspan"] > 1 for c in cells) else 1
                cap, tnum, is_cont = _find_caption_for_table(words, bbox)
                raw_tables.append({
                    "pdf_page": p_idx + 1,
                    "bbox": bbox,
                    "method": "lattice_lines",
                    "caption": cap,
                    "table_number": tnum,
                    "is_continuation": is_cont,
                    "has_merged_cells": has_merged,
                    "header_row_count": header_rows,
                    "n_rows": len(grid),
                    "n_cols": max(len(r) for r in grid),
                    "grid": grid,
                    "cells": cells,
                    "markdown": _grid_to_markdown(grid),
                    "html": _cells_to_html(cells, header_rows=header_rows),
                })

        tl_tables = _extract_three_line_tables(page, found_bboxes)
        for tl in tl_tables:
            bbox = tl["bbox"]
            grid = tl["grid"]
            cells = tl["cells"]
            cap, tnum, is_cont = _find_caption_for_table(words, bbox)
            raw_tables.append({
                "pdf_page": p_idx + 1,
                "bbox": bbox,
                "method": tl["method"],
                "caption": cap,
                "table_number": tnum,
                "is_continuation": is_cont,
                "has_merged_cells": False,
                "header_row_count": tl["header_row_count"],
                "n_rows": len(grid),
                "n_cols": max(len(r) for r in grid),
                "grid": grid,
                "cells": cells,
                "markdown": _grid_to_markdown(grid),
                "html": _cells_to_html(cells, header_rows=tl["header_row_count"]),
            })

    merged: List[Dict[str, Any]] = []
    for tbl in raw_tables:
        if merged:
            prev = merged[-1]
            same_num = (
                tbl["table_number"] is not None
                and prev["table_number"] is not None
                and tbl["table_number"] == prev["table_number"]
            )
            consecutive_page = tbl["pdf_page"] == prev["pages"][-1] + 1
            same_col_count = tbl["n_cols"] == prev["n_cols"]
            same_header = (
                bool(tbl["grid"])
                and bool(prev["grid"])
                and [c.lower() for c in tbl["grid"][0]] == [c.lower() for c in prev["grid"][0]]
            )
            if consecutive_page and (tbl["is_continuation"] or same_num) and same_col_count:
                rows_to_add = tbl["grid"][1:] if same_header else tbl["grid"]
                prev["grid"].extend(rows_to_add)
                prev["pages"].append(tbl["pdf_page"])
                prev["bboxes_by_page"].append({"pdf_page": tbl["pdf_page"], "bbox": tbl["bbox"]})
                prev["n_rows"] = len(prev["grid"])
                prev["merged_from_continuation"] = True
                prev["cells"] = _grid_to_cells(prev["grid"])
                prev["markdown"] = _grid_to_markdown(prev["grid"])
                prev["html"] = _cells_to_html(prev["cells"], header_rows=prev["header_row_count"])
                continue

        entry = dict(tbl)
        entry["table_id"] = f"T{len(merged) + 1}"
        entry["pages"] = [tbl["pdf_page"]]
        entry["bboxes_by_page"] = [{"pdf_page": tbl["pdf_page"], "bbox": tbl["bbox"]}]
        entry["merged_from_continuation"] = False
        merged.append(entry)

    return merged
