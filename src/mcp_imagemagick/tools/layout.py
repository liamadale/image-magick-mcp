"""Layout tools: draw_table, define_grid, annotate_region, draw_progress_bar."""

from __future__ import annotations

import asyncio

from mcp.server.fastmcp import FastMCP

from ..magick import (
    MAGICK_BIN,
    _sanitize_cell,
    resolve_font,
    run,
    safe_output_path,
    validate_color,
    validate_path_exists,
)

# In-memory grid registry
_grids: dict[str, dict] = {}
_grids_lock = asyncio.Lock()


def register(server: FastMCP) -> None:
    @server.tool()
    async def draw_table(
        image_path: str,
        x: int,
        y: int,
        headers: list[str],
        rows: list[list[str]],
        col_widths: list[int] | None = None,
        row_height: int = 28,
        font: str = "JetBrainsMono-Nerd-Font",
        font_size: int = 13,
        header_bg: str = "#3c3836",
        header_fg: str = "#d79921",
        cell_fg: str = "#ebdbb2",
        border_color: str = "#504945",
        output_path: str | None = None,
    ) -> str:
        """Draw a table with headers and rows at a given position."""
        validate_path_exists(image_path)
        out = safe_output_path(image_path, output_path)
        n_cols = len(headers)
        widths = col_widths or [150] * n_cols
        if len(widths) != n_cols:
            raise ValueError(f"col_widths length ({len(widths)}) must match headers ({n_cols})")
        total_w = sum(widths)
        total_h = row_height * (1 + len(rows))
        font_bold = await resolve_font(font, "bold")
        font_reg = await resolve_font(font, "regular")
        ty = int(font_size * 0.7)

        cmd: list[str] = [MAGICK_BIN, image_path]
        # Header background
        cmd += ["-fill", header_bg, "-stroke", "none",
                "-draw", f"rectangle {x},{y} {x + total_w},{y + row_height}"]
        # Header text
        cx = x
        for i, h in enumerate(headers):
            cmd += ["-font", font_bold, "-pointsize", str(font_size),
                    "-fill", header_fg, "-stroke", "none",
                    "-draw", f"text {cx + 6},{y + ty + 4} '{_sanitize_cell(h)}'"]
            cx += widths[i]
        # Row text
        for r_idx, row in enumerate(rows):
            ry = y + row_height * (r_idx + 1)
            cx = x
            for c_idx, cell in enumerate(row):
                cmd += ["-font", font_reg, "-pointsize", str(font_size),
                        "-fill", cell_fg, "-stroke", "none",
                        "-draw", f"text {cx + 6},{ry + ty + 4} '{_sanitize_cell(cell)}'"]
                cx += widths[c_idx]
        # Horizontal grid lines
        for r_idx in range(1 + len(rows) + 1):
            ly = y + row_height * r_idx
            cmd += ["-stroke", border_color, "-strokewidth", "1",
                    "-draw", f"line {x},{ly} {x + total_w},{ly}"]
        # Vertical grid lines
        cx = x
        for w in widths:
            cmd += ["-stroke", border_color, "-strokewidth", "1",
                    "-draw", f"line {cx},{y} {cx},{y + total_h}"]
            cx += w
        cmd += ["-stroke", border_color, "-strokewidth", "1",
                "-draw", f"line {x + total_w},{y} {x + total_w},{y + total_h}"]
        cmd.append(out)
        await run(cmd)
        return f"Drew {n_cols}x{len(rows)} table at ({x},{y}) on {out}"

    @server.tool()
    async def define_grid(
        image_path: str,
        columns: int,
        rows: int,
        margin: int = 20,
        gap: int = 10,
        grid_name: str = "default",
    ) -> str:
        """Define a named grid over a canvas (does not draw anything).

        Returns a coordinate map of regions named 'r{row}c{col}'.
        """
        validate_path_exists(image_path)
        result = await run([MAGICK_BIN, "identify", "-format", "%w %h", image_path], capture=True)
        img_w, img_h = map(int, result.strip().split()[:2])
        usable_w = img_w - 2 * margin - (columns - 1) * gap
        usable_h = img_h - 2 * margin - (rows - 1) * gap
        cell_w = usable_w // columns
        cell_h = usable_h // rows
        regions = {}
        for r in range(rows):
            for c in range(columns):
                name = f"r{r}c{c}"
                regions[name] = {
                    "x": margin + c * (cell_w + gap),
                    "y": margin + r * (cell_h + gap),
                    "w": cell_w,
                    "h": cell_h,
                }
        async with _grids_lock:
            _grids[grid_name] = {"regions": regions, "image_path": image_path}
        region_list = ", ".join(f"{k}: ({v['x']},{v['y']} {v['w']}x{v['h']})" for k, v in regions.items())
        return f"Grid '{grid_name}' created: {region_list}"

    @server.tool()
    async def annotate_region(
        image_path: str,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        label: str,
        highlight_color: str = "#d79921",
        label_color: str = "#ebdbb2",
        font_size: int = 14,
        arrow: bool = False,
        output_path: str | None = None,
    ) -> str:
        """Highlight a region with a box and label. Optionally draw an arrow pointing to it."""
        validate_path_exists(image_path)
        validate_color(highlight_color, "highlight_color")
        validate_color(label_color, "label_color")
        out = safe_output_path(image_path, output_path)
        font_path = await resolve_font("JetBrainsMono-Nerd-Font", "bold")
        label_y = y1 - 6 if y1 > 20 else y2 + font_size + 4
        cmd = [
            MAGICK_BIN, image_path,
            "-stroke", highlight_color, "-fill", "none", "-strokewidth", "2",
            "-draw", f"rectangle {x1},{y1} {x2},{y2}",
            "-font", font_path, "-pointsize", str(font_size),
            "-fill", label_color, "-stroke", "none",
            "-draw", f"text {x1},{label_y} '{_sanitize_cell(label)}'",
        ]
        if arrow:
            mid_x = (x1 + x2) // 2
            cmd += [
                "-stroke", highlight_color, "-fill", "none", "-strokewidth", "2",
                "-draw", f"line {mid_x},{max(0, y1 - 30)} {mid_x},{y1 - 2}",
            ]
        cmd.append(out)
        await run(cmd)
        return f"Annotated region on {out}"

    @server.tool()
    async def draw_progress_bar(
        image_path: str,
        x: int,
        y: int,
        width: int,
        height: int = 20,
        percent: float = 50.0,
        fill_color: str = "#d79921",
        bg_color: str = "#3c3836",
        border_color: str = "#504945",
        show_label: bool = True,
        output_path: str | None = None,
    ) -> str:
        """Draw a progress bar with percentage fill and optional label."""
        validate_path_exists(image_path)
        validate_color(fill_color, "fill_color")
        validate_color(bg_color, "bg_color")
        validate_color(border_color, "border_color")
        percent = max(0.0, min(100.0, percent))
        out = safe_output_path(image_path, output_path)
        fill_w = int(width * percent / 100)
        cmd = [
            MAGICK_BIN, image_path,
            "-fill", bg_color, "-stroke", border_color, "-strokewidth", "1",
            "-draw", f"rectangle {x},{y} {x + width},{y + height}",
            "-fill", fill_color, "-stroke", "none",
            "-draw", f"rectangle {x + 1},{y + 1} {x + fill_w},{y + height - 1}",
        ]
        if show_label:
            font_path = await resolve_font("JetBrainsMono-Nerd-Font", "regular")
            label_y = y + int(height * 0.7)
            cmd += [
                "-font", font_path, "-pointsize", str(max(10, height - 6)),
                "-fill", "white", "-stroke", "none",
                "-draw", f"text {x + 4},{label_y} '{int(percent)}%'",
            ]
        cmd.append(out)
        await run(cmd)
        return f"Drew progress bar ({int(percent)}%) on {out}"
