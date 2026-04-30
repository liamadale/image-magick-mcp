"""Composite tools: composite, add_image, add_border, set_opacity, flatten, add_watermark."""

from __future__ import annotations

from pathlib import Path

from mcp.server.fastmcp import FastMCP

from ..magick import (
    resolve_font,
    run,
    safe_output_path,
    validate_color,
    validate_path_exists,
)


def register(server: FastMCP) -> None:
    @server.tool()
    async def composite(
        base_path: str,
        overlay_path: str,
        x: int = 0,
        y: int = 0,
        output_path: str | None = None,
    ) -> str:
        """Overlay one image on top of another."""
        validate_path_exists(base_path)
        validate_path_exists(overlay_path)
        out = safe_output_path(base_path, output_path)
        await run([
            "magick", base_path, overlay_path,
            "-gravity", "None", "-geometry", f"+{x}+{y}",
            "-composite", out,
        ])
        return f"Composited {overlay_path} onto {base_path} at {out}"

    @server.tool()
    async def add_image(
        image_path: str,
        overlay_path: str,
        x: int = 0,
        y: int = 0,
        width: int | None = None,
        height: int | None = None,
        output_path: str | None = None,
    ) -> str:
        """Place an external image at a position, optionally resized."""
        validate_path_exists(image_path)
        validate_path_exists(overlay_path)
        out = safe_output_path(image_path, output_path)
        resize_args: list[str] = []
        if width and height:
            resize_args = ["-resize", f"{width}x{height}"]
        elif width:
            resize_args = ["-resize", f"{width}x"]
        elif height:
            resize_args = ["-resize", f"x{height}"]
        await run([
            "magick", image_path,
            "(", overlay_path, *resize_args, ")",
            "-gravity", "None", "-geometry", f"+{x}+{y}",
            "-composite", out,
        ])
        return f"Placed {overlay_path} at ({x},{y}) on {out}"

    @server.tool()
    async def add_border(
        image_path: str,
        size: int = 10,
        color: str = "#282828",
        output_path: str | None = None,
    ) -> str:
        """Add a uniform border/padding around an image."""
        validate_path_exists(image_path)
        validate_color(color, "color")
        if size < 0:
            raise ValueError(f"size must be >= 0, got {size}")
        out = safe_output_path(image_path, output_path)
        await run([
            "magick", image_path,
            "-bordercolor", color, "-border", str(size),
            out,
        ])
        return f"Added {size}px border on {out}"

    @server.tool()
    async def set_opacity(
        image_path: str,
        opacity: float = 0.5,
        output_path: str | None = None,
    ) -> str:
        """Set image opacity (0.0 = transparent, 1.0 = opaque)."""
        validate_path_exists(image_path)
        if not (0.0 <= opacity <= 1.0):
            raise ValueError(f"opacity must be 0.0–1.0, got {opacity}")
        out = safe_output_path(image_path, output_path)
        if Path(out).suffix.lower() in {".jpg", ".jpeg"}:
            raise ValueError("JPEG does not support alpha. Use .png output.")
        await run([
            "magick", image_path,
            "-alpha", "set", "-channel", "A",
            "-evaluate", "multiply", str(opacity), "+channel",
            out,
        ])
        return f"Set opacity to {int(opacity * 100)}% on {out}"

    @server.tool()
    async def flatten(
        image_path: str,
        background: str = "white",
        output_path: str | None = None,
    ) -> str:
        """Flatten all layers onto a solid background."""
        validate_path_exists(image_path)
        validate_color(background, "background")
        out = safe_output_path(image_path, output_path)
        await run(["magick", image_path, "-background", background, "-flatten", out])
        return f"Flattened onto {background} at {out}"

    @server.tool()
    async def add_watermark(
        image_path: str,
        text: str | None = None,
        watermark_image: str | None = None,
        opacity: float = 0.3,
        gravity: str = "SouthEast",
        output_path: str | None = None,
    ) -> str:
        """Add a text or image watermark at a given gravity position."""
        validate_path_exists(image_path)
        if not text and not watermark_image:
            raise ValueError("Provide either text or watermark_image")
        out = safe_output_path(image_path, output_path)
        if watermark_image:
            validate_path_exists(watermark_image)
            await run([
                "magick", image_path,
                "(", watermark_image, "-alpha", "set",
                "-channel", "A", "-evaluate", "multiply", str(opacity), "+channel", ")",
                "-gravity", gravity, "-composite", out,
            ])
        else:
            font_path = await resolve_font("JetBrainsMono-Nerd-Font", "regular")
            await run([
                "magick", image_path,
                "-font", font_path, "-pointsize", "24",
                "-fill", f"rgba(255,255,255,{opacity})",
                "-gravity", gravity, "-annotate", "+10+10", text,
                out,
            ])
        return f"Added watermark on {out}"
