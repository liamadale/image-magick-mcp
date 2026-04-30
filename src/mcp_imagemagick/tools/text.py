"""Text tools: add_text, add_text_block, measure_text."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from ..magick import (
    MAGICK_BIN,
    SAFE_PATH_ROOT,
    SUBPROCESS_TIMEOUT,
    resolve_font,
    run,
    safe_output_path,
    validate_color,
    validate_path_exists,
)


def register(server: FastMCP) -> None:
    @server.tool()
    async def add_text(
        image_path: str,
        text: str,
        x: int,
        y: int,
        font: str = "JetBrainsMono-Nerd-Font",
        size: int = 16,
        color: str = "#ebdbb2",
        weight: str = "regular",
        output_path: str | None = None,
    ) -> str:
        """Add text to an image. (x, y) is the top-left corner of the text."""
        validate_path_exists(image_path)
        validate_color(color, "color")
        out = safe_output_path(image_path, output_path)
        font_path = await resolve_font(font, weight)
        baseline_y = y + int(size * 0.8)
        await run([
            "magick", image_path,
            "-font", font_path, "-pointsize", str(size), "-fill", color,
            "-annotate", f"+{x}+{baseline_y}", text,
            out,
        ])
        return f"Added text at ({x},{y}) on {out}"

    @server.tool()
    async def add_text_block(
        image_path: str,
        text: str,
        x: int,
        y: int,
        width: int,
        height: int | None = None,
        font: str = "JetBrainsMono-Nerd-Font",
        size: int = 16,
        color: str = "#ebdbb2",
        weight: str = "regular",
        output_path: str | None = None,
    ) -> str:
        """Add word-wrapped multiline text within a bounding box using caption:."""
        validate_path_exists(image_path)
        validate_color(color, "color")
        out = safe_output_path(image_path, output_path)
        font_path = await resolve_font(font, weight)
        size_spec = f"{width}x{height}" if height else f"{width}x"
        await run([
            "magick", image_path,
            "(", "-background", "none", "-fill", color,
            "-font", font_path, "-pointsize", str(size),
            "-size", size_spec, f"caption:{text}", ")",
            "-gravity", "None", "-geometry", f"+{x}+{y}",
            "-composite", out,
        ])
        return f"Added text block at ({x},{y}) width={width} on {out}"

    @server.tool()
    async def measure_text(
        text: str,
        font: str = "JetBrainsMono-Nerd-Font",
        size: int = 16,
        weight: str = "regular",
    ) -> str:
        """Return the bounding box (width, height) of a text string for layout math."""
        if not text:
            return "'': 0x0"
        font_path = await resolve_font(font, weight)
        fd, tmp = tempfile.mkstemp(suffix=".txt", dir=str(SAFE_PATH_ROOT))
        try:
            with os.fdopen(fd, "w") as f:
                f.write(text)
            proc = await asyncio.create_subprocess_exec(
                MAGICK_BIN, "-font", font_path, "-pointsize", str(size),
                f"label:@{tmp}", "-format", "%wx%h", "info:",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=SUBPROCESS_TIMEOUT)
        finally:
            Path(tmp).unlink(missing_ok=True)
        if proc.returncode != 0:
            raise RuntimeError(f"measure_text error: {stderr.decode()}")
        return f"{text!r} at {size}pt: {stdout.decode().strip()}"
