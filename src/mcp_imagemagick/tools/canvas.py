"""Canvas tools: create_image, gradient."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from ..magick import (
    SAFE_PATH_ROOT,
    run,
    validate_color,
    validate_dimension,
    validate_output_path,
)


def register(server: FastMCP) -> None:
    @server.tool()
    async def create_image(
        width: int,
        height: int,
        background: str = "#282828",
        output_path: str | None = None,
    ) -> str:
        """Create a new image canvas."""
        validate_dimension(width, "width")
        validate_dimension(height, "height")
        validate_color(background, "background")
        out = output_path or str(SAFE_PATH_ROOT / "canvas.png")
        validate_output_path(out)
        await run(["magick", "-size", f"{width}x{height}", f"xc:{background}", out])
        return f"Created {width}x{height} image at {out}"

    @server.tool()
    async def gradient(
        width: int,
        height: int,
        color_from: str = "#282828",
        color_to: str = "#3c3836",
        direction: str = "vertical",
        output_path: str | None = None,
    ) -> str:
        """Create a gradient image. Direction: vertical, horizontal, or radial."""
        validate_dimension(width, "width")
        validate_dimension(height, "height")
        validate_color(color_from, "color_from")
        validate_color(color_to, "color_to")
        out = output_path or str(SAFE_PATH_ROOT / "gradient.png")
        validate_output_path(out)
        if direction == "radial":
            cmd = ["magick", "-size", f"{width}x{height}", f"radial-gradient:{color_from}-{color_to}", out]
        elif direction == "horizontal":
            cmd = ["magick", "-size", f"{height}x{width}", f"gradient:{color_from}-{color_to}", "-transpose", out]
        else:
            cmd = ["magick", "-size", f"{width}x{height}", f"gradient:{color_from}-{color_to}", out]
        await run(cmd)
        return f"Created {direction} gradient at {out}"
