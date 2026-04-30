"""Convert tools: resize, crop, apply_filter, convert_format, rounded_crop."""

from __future__ import annotations

from pathlib import Path

from mcp.server.fastmcp import FastMCP

from ..magick import (
    MAGICK_BIN,
    SAFE_PATH_ROOT,
    run,
    safe_output_path,
    validate_dimension,
    validate_output_path,
    validate_path_exists,
)


def register(server: FastMCP) -> None:
    @server.tool()
    async def resize(
        image_path: str,
        width: int,
        height: int,
        output_path: str | None = None,
    ) -> str:
        """Resize an image."""
        validate_path_exists(image_path)
        validate_dimension(width, "width")
        validate_dimension(height, "height")
        out = safe_output_path(image_path, output_path)
        await run(["magick", image_path, "-resize", f"{width}x{height}", out])
        return f"Resized to {width}x{height} at {out}"

    @server.tool()
    async def crop(
        image_path: str,
        width: int,
        height: int,
        x: int = 0,
        y: int = 0,
        output_path: str | None = None,
    ) -> str:
        """Crop an image."""
        validate_path_exists(image_path)
        validate_dimension(width, "width")
        validate_dimension(height, "height")
        out = safe_output_path(image_path, output_path)
        await run(["magick", image_path, "-crop", f"{width}x{height}+{x}+{y}", "+repage", out])
        return f"Cropped to {width}x{height}+{x}+{y} at {out}"

    @server.tool()
    async def apply_filter(
        image_path: str,
        filter: str,
        intensity: float = 2.0,
        output_path: str | None = None,
    ) -> str:
        """Apply a filter: blur, sharpen, shadow, grayscale, sepia, or normalize.

        shadow expands the canvas by ~(4 + intensity) pixels in each direction.
        """
        validate_path_exists(image_path)
        out = safe_output_path(image_path, output_path)
        filters = {
            "blur":      ["-blur", f"0x{intensity}"],
            "sharpen":   ["-sharpen", f"0x{intensity}"],
            "shadow":    ["(", "+clone", "-background", "black",
                          "-shadow", f"80x{intensity}+4+4", ")",
                          "+swap", "-background", "none", "-layers", "merge"],
            "grayscale": ["-colorspace", "Gray"],
            "sepia":     ["-sepia-tone", f"{min(int(intensity * 40), 100)}%"],
            "normalize": ["-normalize"],
        }
        if filter not in filters:
            raise ValueError(f"Unknown filter {filter!r}. Options: {', '.join(filters)}")
        await run(["magick", image_path] + filters[filter] + [out])
        return f"Applied {filter} on {out}"

    @server.tool()
    async def convert_format(
        image_path: str,
        format: str = "jpeg",
        quality: int = 90,
        output_path: str | None = None,
    ) -> str:
        """Convert an image to another format (jpeg, webp, pdf, gif, bmp, png, tiff)."""
        validate_path_exists(image_path)
        allowed = {"jpeg", "jpg", "webp", "pdf", "gif", "bmp", "png", "tiff"}
        fmt = format.lower()
        if fmt not in allowed:
            raise ValueError(f"Unsupported format {fmt!r}. Options: {', '.join(sorted(allowed))}")
        if not output_path:
            ext = "jpg" if fmt == "jpeg" else fmt
            stem = Path(image_path).stem
            candidate = str(SAFE_PATH_ROOT / f"{stem}.{ext}")
            if str(Path(image_path).resolve()) == str(Path(candidate).resolve()):
                candidate = str(SAFE_PATH_ROOT / f"{stem}_converted.{ext}")
            output_path = candidate
        validate_output_path(output_path)
        quality_args = ["-quality", str(quality)] if fmt in {"jpeg", "jpg", "webp", "tiff"} else []
        await run([MAGICK_BIN, image_path] + quality_args + [output_path])
        return f"Converted to {fmt} at {output_path}"

    @server.tool()
    async def rounded_crop(
        image_path: str,
        radius: int = 20,
        output_path: str | None = None,
    ) -> str:
        """Crop an image to a rounded rectangle shape using a mask."""
        validate_path_exists(image_path)
        out = safe_output_path(image_path, output_path)
        result = await run(["magick", "identify", "-format", "%w %h", image_path], capture=True)
        w, h = result.strip().split()
        await run([
            "magick", image_path,
            "(", "-size", f"{w}x{h}", "xc:none",
            "-draw", f"roundrectangle 0,0 {int(w)-1},{int(h)-1} {radius},{radius}", ")",
            "-compose", "DstIn", "-composite", out,
        ])
        return f"Rounded crop (r={radius}) at {out}"
