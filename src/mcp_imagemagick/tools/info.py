"""Info tools: get_info, get_thumbnail, list_fonts, diff_images, get_colors."""

from __future__ import annotations

import asyncio
import base64
import re
import uuid
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ImageContent

from ..magick import (
    IS_WINDOWS,
    MAGICK_BIN,
    SAFE_PATH_ROOT,
    SUBPROCESS_TIMEOUT,
    run,
    validate_output_path,
    validate_path_exists,
)

MAX_THUMB_BYTES = 512_000


def register(server: FastMCP) -> None:
    @server.tool()
    async def get_info(image_path: str) -> str:
        """Get image dimensions and format."""
        validate_path_exists(image_path)
        result = await run([MAGICK_BIN, "identify", "-format", "%w %h %m", image_path], capture=True)
        w, h, fmt = result.strip().split()[:3]
        return f"{image_path}: {w}x{h} {fmt}"

    @server.tool()
    async def get_thumbnail(image_path: str, max_size: int = 512) -> ImageContent:
        """Return a PNG thumbnail of an image for LLM preview."""
        validate_path_exists(image_path)
        if not (1 <= max_size <= 2048):
            raise ValueError(f"max_size must be 1–2048, got {max_size}")
        thumb_path = str(SAFE_PATH_ROOT / f"_thumb_{uuid.uuid4().hex[:8]}.png")
        try:
            await run([MAGICK_BIN, image_path, "-resize", f"{max_size}x{max_size}>", "-quality", "85", thumb_path])
            data = Path(thumb_path).read_bytes()
            if len(data) > MAX_THUMB_BYTES:
                cur_size = max_size // 2
                for quality in (60, 40, 20):
                    await run([MAGICK_BIN, image_path, "-resize", f"{cur_size}x{cur_size}>", "-quality", str(quality), thumb_path])
                    data = Path(thumb_path).read_bytes()
                    if len(data) <= MAX_THUMB_BYTES:
                        break
                    cur_size //= 2
                if len(data) > MAX_THUMB_BYTES:
                    raise RuntimeError(f"Thumbnail still {len(data)} bytes after reduction; limit is {MAX_THUMB_BYTES}")
            return ImageContent(type="image", data=base64.b64encode(data).decode(), mimeType="image/png")
        finally:
            Path(thumb_path).unlink(missing_ok=True)

    @server.tool()
    async def list_fonts(query: str = "") -> str:
        """List available system fonts, optionally filtered by name."""
        if IS_WINDOWS:
            proc = await asyncio.create_subprocess_exec(
                "magick", "-list", "font",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await proc.communicate()
            families: set[str] = set()
            for line in stdout.decode().splitlines():
                line = line.strip()
                if line.startswith("Family:"):
                    families.add(line.split(":", 1)[1].strip())
        else:
            proc = await asyncio.create_subprocess_exec(
                "fc-list", "--format=%{family}\n",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await proc.communicate()
            families = set()
            for line in stdout.decode().strip().splitlines():
                for name in line.split(","):
                    name = name.strip()
                    if name:
                        families.add(name)
        result = sorted(families)
        if query:
            result = [f for f in result if query.lower() in f.lower()]
        return "\n".join(result) or "No fonts matched."

    @server.tool()
    async def diff_images(
        image_path: str,
        image_b: str,
        output_path: str | None = None,
        fuzz: int = 10,
    ) -> str:
        """Compare two images and produce a diff image highlighting differences."""
        validate_path_exists(image_path)
        validate_path_exists(image_b)
        out = output_path or str(SAFE_PATH_ROOT / "diff.png")
        validate_output_path(out)
        cmd = [
            MAGICK_BIN, "compare", "-metric", "RMSE", "-fuzz", f"{fuzz}%",
            "-highlight-color", "#fb4934", "-lowlight-color", "none",
            image_path, image_b, out,
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=SUBPROCESS_TIMEOUT)
        metric = stderr.decode().strip()
        if proc.returncode >= 2:
            raise RuntimeError(f"ImageMagick compare error: {metric}")
        return f"Diff saved to {out}. RMSE: {metric}"

    @server.tool()
    async def get_colors(image_path: str, count: int = 5) -> str:
        """Extract dominant colors from an image."""
        validate_path_exists(image_path)
        result = await run(
            [MAGICK_BIN, image_path, "+dither", "-colors", str(count), "-unique-colors", "-depth", "8", "txt:-"],
            capture=True,
        )
        colors = []
        for line in result.strip().splitlines()[1:]:
            if "#" in line:
                m = re.search(r"#[0-9A-Fa-f]{6}", line)
                if m:
                    colors.append(m.group())
        return f"Dominant colors: {', '.join(colors)}"
