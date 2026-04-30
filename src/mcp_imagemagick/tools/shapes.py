"""Shape tools: draw_rect, draw_line, draw_circle, draw_polygon, draw_arrow."""

from __future__ import annotations

import math

from mcp.server.fastmcp import FastMCP

from ..magick import (
    run,
    safe_output_path,
    validate_color,
    validate_dimension,
    validate_path_exists,
)


def register(server: FastMCP) -> None:
    @server.tool()
    async def draw_rect(
        image_path: str,
        x1: int, y1: int,
        x2: int, y2: int,
        fill: str = "none",
        stroke: str = "#d79921",
        stroke_width: int = 2,
        radius: int = 0,
        output_path: str | None = None,
    ) -> str:
        """Draw a rectangle on an image."""
        validate_path_exists(image_path)
        validate_color(fill, "fill")
        validate_color(stroke, "stroke")
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        if x1 > x2:
            x1, x2 = x2, x1
        if y1 > y2:
            y1, y2 = y2, y1
        radius = int(radius)
        if radius < 0:
            raise ValueError(f"radius must be >= 0, got {radius}")
        out = safe_output_path(image_path, output_path)
        shape = f"roundrectangle {x1},{y1} {x2},{y2} {radius},{radius}" if radius else f"rectangle {x1},{y1} {x2},{y2}"
        await run([
            "magick", image_path,
            "-fill", fill, "-stroke", stroke, "-strokewidth", str(stroke_width),
            "-draw", shape, out,
        ])
        return f"Drew rect on {out}"

    @server.tool()
    async def draw_line(
        image_path: str,
        x1: int, y1: int,
        x2: int, y2: int,
        color: str = "#d79921",
        width: int = 1,
        output_path: str | None = None,
    ) -> str:
        """Draw a line on an image."""
        validate_path_exists(image_path)
        validate_color(color, "color")
        if width < 1:
            raise ValueError(f"width must be >= 1, got {width}")
        out = safe_output_path(image_path, output_path)
        await run([
            "magick", image_path,
            "-stroke", color, "-strokewidth", str(width),
            "-draw", f"line {x1},{y1} {x2},{y2}", out,
        ])
        return f"Drew line on {out}"

    @server.tool()
    async def draw_circle(
        image_path: str,
        cx: int, cy: int,
        radius: int,
        fill: str = "none",
        stroke: str = "#d79921",
        stroke_width: int = 2,
        output_path: str | None = None,
    ) -> str:
        """Draw a circle on an image."""
        validate_path_exists(image_path)
        validate_dimension(radius, "radius")
        validate_color(fill, "fill")
        validate_color(stroke, "stroke")
        out = safe_output_path(image_path, output_path)
        edge_x = cx + radius
        await run([
            "magick", image_path,
            "-fill", fill, "-stroke", stroke, "-strokewidth", str(stroke_width),
            "-draw", f"circle {cx},{cy} {edge_x},{cy}", out,
        ])
        return f"Drew circle on {out}"

    @server.tool()
    async def draw_polygon(
        image_path: str,
        points: list[list[int]],
        fill: str = "none",
        stroke: str = "#d79921",
        stroke_width: int = 2,
        output_path: str | None = None,
    ) -> str:
        """Draw a polygon from a list of [x,y] points."""
        validate_path_exists(image_path)
        validate_color(fill, "fill")
        validate_color(stroke, "stroke")
        if len(points) < 3:
            raise ValueError("Polygon requires at least 3 points")
        out = safe_output_path(image_path, output_path)
        coords = " ".join(f"{x},{y}" for x, y in points)
        await run([
            "magick", image_path,
            "-fill", fill, "-stroke", stroke, "-strokewidth", str(stroke_width),
            "-draw", f"polygon {coords}", out,
        ])
        return f"Drew polygon on {out}"

    @server.tool()
    async def draw_arrow(
        image_path: str,
        x1: int, y1: int,
        x2: int, y2: int,
        color: str = "#d79921",
        width: int = 2,
        head_size: int = 12,
        output_path: str | None = None,
    ) -> str:
        """Draw a line with an arrowhead pointing from (x1,y1) to (x2,y2)."""
        validate_path_exists(image_path)
        validate_color(color, "color")
        if width < 1:
            raise ValueError(f"width must be >= 1, got {width}")
        if x1 == x2 and y1 == y2:
            raise ValueError("Arrow start and end points must be distinct")
        out = safe_output_path(image_path, output_path)
        angle = math.atan2(y2 - y1, x2 - x1)
        a1 = angle + math.radians(150)
        a2 = angle - math.radians(150)
        hx1, hy1 = int(x2 + head_size * math.cos(a1)), int(y2 + head_size * math.sin(a1))
        hx2, hy2 = int(x2 + head_size * math.cos(a2)), int(y2 + head_size * math.sin(a2))
        await run([
            "magick", image_path,
            "-stroke", color, "-strokewidth", str(width), "-fill", color,
            "-draw", f"line {x1},{y1} {x2},{y2}",
            "-draw", f"polygon {x2},{y2} {hx1},{hy1} {hx2},{hy2}",
            out,
        ])
        return f"Drew arrow on {out}"
