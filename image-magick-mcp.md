# ImageMagick MCP Server — Implementation Plan

## Overview

A Python-based MCP server that exposes ImageMagick operations as structured tools, enabling LLMs to generate and manipulate images through typed parameters instead of raw shell commands.

## Architecture

```
LLM (Claude, etc.)
    ↕ JSON-RPC over stdio
MCP Server (Python)
    ↕ subprocess calls
ImageMagick (convert / magick)
```

- **Transport:** stdio (standard for local MCP servers)
- **Protocol:** MCP 2024-11-05 (JSON-RPC 2.0)
- **Backend:** subprocess calls to `magick` (ImageMagick 7+ required)
- **Language:** Python 3.10+
- **Dependencies:** `mcp` SDK (Anthropic's official Python SDK)

> **⚠️ Requires ImageMagick 7 (preferred) or 6.** At startup, the server detects `magick` (IM7) or falls back to `convert` (IM6). The detected binary is stored as `MAGICK_BIN` and used throughout. IM6 fallback maps subcommands: `magick identify` → `identify`, `magick compare` → `compare`.

## Project Structure

```
mcp-imagemagick/
├── pyproject.toml
├── README.md
├── src/
│   └── mcp_imagemagick/
│       ├── __init__.py
│       ├── server.py        # MCP server + tool dispatch + batch
│       ├── magick.py         # Command runner, validation, safe_output_path
│       └── tools/
│           ├── __init__.py
│           ├── canvas.py     # create_image, gradient
│           ├── text.py       # add_text, add_text_block, measure_text
│           ├── shapes.py     # draw_rect, draw_line, draw_circle, draw_polygon, draw_arrow
│           ├── composite.py  # composite, add_image, add_border, set_opacity, flatten, add_watermark
│           ├── convert.py    # resize, crop, apply_filter, convert_format
│           ├── layout.py     # draw_table, define_grid, annotate_region, draw_progress_bar
│           ├── info.py       # get_info, get_thumbnail, list_fonts, diff_images, get_colors
│           └── manage.py     # cleanup, undo, save_state, restore_state, stack_images, rounded_crop
```

## Input Validation

All tool parameters are validated before building commands. The MCP SDK provides type hints but does not enforce them at runtime, so we validate explicitly.

```python
import re
import sys
import tempfile
from pathlib import Path

SAFE_PATH_ROOT = Path(tempfile.gettempdir()) / "mcp_imagemagick"
SAFE_PATH_ROOT.mkdir(parents=True, exist_ok=True)
IS_WINDOWS = sys.platform == "win32"

# Named colors: well-known X11/ImageMagick color names
_NAMED_COLORS = frozenset({
    "none", "transparent", "black", "white", "red", "green", "blue",
    "yellow", "cyan", "magenta", "orange", "purple", "pink", "gray",
    "grey", "brown", "navy", "teal", "olive", "maroon", "lime",
    "aqua", "silver", "gold", "coral", "salmon", "tomato", "wheat",
    "ivory", "linen", "khaki", "plum", "orchid", "violet", "indigo",
    "lightgray", "lightgrey", "darkgray", "darkgrey",
    "lightblue", "darkblue", "lightgreen", "darkgreen",
    "lightcyan", "darkcyan", "lightred", "darkred",
    "lightyellow", "darkyellow", "lightpink", "darkpink",
    "lightsalmon", "darksalmon", "lightcoral",
    "darkviolet", "darkorange", "darkkhaki",
})
_HEX_RE = re.compile(r"^#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})$")
_RGB_RE = re.compile(r"^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$")
MAX_DIMENSION = 16384

def validate_color(value: str, name: str = "color") -> None:
    if _HEX_RE.match(value):
        return
    if value in _NAMED_COLORS:
        return
    m = _RGB_RE.match(value)
    if m and all(0 <= int(v) <= 255 for v in m.groups()):
        return
    raise ValueError(f"Invalid {name}: {value!r}")

def validate_dimension(value: int, name: str = "dimension") -> None:
    if not (1 <= value <= MAX_DIMENSION):
        raise ValueError(f"{name} must be 1–{MAX_DIMENSION}, got {value}")

def validate_path_exists(path: str) -> None:
    if not Path(path).is_file():
        raise FileNotFoundError(f"Image not found: {path}")

def validate_output_path(path: str) -> None:
    """Ensure output path is inside SAFE_PATH_ROOT."""
    resolved = Path(path).resolve()
    if not str(resolved).startswith(str(SAFE_PATH_ROOT.resolve())):
        raise ValueError(f"Output path must be inside {SAFE_PATH_ROOT}: {path}")

def safe_output_path(image_path: str, output_path: str | None, suffix: str = "_out") -> str:
    """Return output_path if given (validated), otherwise derive a safe default inside SAFE_PATH_ROOT."""
    if output_path:
        validate_output_path(output_path)
        return output_path
    # Always derive inside SAFE_PATH_ROOT, even if input is elsewhere
    p = Path(image_path)
    result = str(SAFE_PATH_ROOT / f"{p.stem}{suffix}{p.suffix}")
    return result

def coerce_int(*values: any) -> tuple[int, ...]:
    """Coerce coordinate values to int. Handles float/string from JSON."""
    return tuple(int(v) for v in values)
```

Every tool calls the relevant validators before building its command. The `safe_output_path` helper ensures tools never silently overwrite the input file and all output stays inside `SAFE_PATH_ROOT`. Color validation uses an explicit allowlist of named colors and range-checks rgb() values (0–255). All coordinate parameters should be passed through `coerce_int()` or wrapped in `int()` to handle float/string values from JSON.

## Tool Definitions

### 1. `create_image`

Creates a blank canvas.

```python
@server.tool()
async def create_image(
    width: int,
    height: int,
    background: str = "#282828",
    output_path: str | None = None
) -> str:
    """Create a new image canvas."""
    validate_dimension(width, "width")
    validate_dimension(height, "height")
    validate_color(background, "background")
    out = output_path or str(SAFE_PATH_ROOT / "canvas.png")
    validate_output_path(out)
    cmd = [
        "magick", "-size", f"{width}x{height}",
        f"xc:{background}", out
    ]
    await run(cmd)
    return f"Created {width}x{height} image at {out}"
```

### 2. `add_text`

Annotates text onto an existing image. The `y` parameter specifies the top-left corner of the text, not the baseline — an internal offset of `~0.8 × font size` is added to convert to ImageMagick's baseline coordinate system.

```python
@server.tool()
async def add_text(
    image_path: str,
    text: str,
    x: int,
    y: int,
    font: str = "JetBrainsMono-Nerd-Font",
    size: int = 16,
    color: str = "#ebdbb2",
    weight: str = "regular",  # "regular" | "bold"
    output_path: str | None = None
) -> str:
    """Add text to an image. (x, y) is the top-left corner of the text."""
    validate_path_exists(image_path)
    validate_color(color, "color")
    out = safe_output_path(image_path, output_path)
    font_path = await resolve_font(font, weight)
    # ImageMagick -annotate uses baseline y; offset so callers specify top-left
    baseline_y = y + int(size * 0.8)
    cmd = [
        "magick", image_path,
        "-font", font_path,
        "-pointsize", str(size),
        "-fill", color,
        "-annotate", f"+{x}+{baseline_y}", text,
        out
    ]
    await run(cmd)
    return f"Added text at ({x},{y}) on {out}"
```

### 3. `draw_rect`

Draws a rectangle (filled or outline).

```python
@server.tool()
async def draw_rect(
    image_path: str,
    x1: int, y1: int,
    x2: int, y2: int,
    fill: str = "none",
    stroke: str = "#d79921",
    stroke_width: int = 2,
    radius: int = 0,
    output_path: str | None = None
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
    cmd = [
        "magick", image_path,
        "-fill", fill,
        "-stroke", stroke,
        "-strokewidth", str(stroke_width),
        "-draw", shape,
        out
    ]
    await run(cmd)
    return f"Drew rect on {out}"
```

### 4. `draw_line`

```python
@server.tool()
async def draw_line(
    image_path: str,
    x1: int, y1: int,
    x2: int, y2: int,
    color: str = "#d79921",
    width: int = 1,
    output_path: str | None = None
) -> str:
    """Draw a line on an image."""
    validate_path_exists(image_path)
    validate_color(color, "color")
    if width < 1:
        raise ValueError(f"width must be >= 1, got {width}")
    out = safe_output_path(image_path, output_path)
    cmd = [
        "magick", image_path,
        "-stroke", color,
        "-strokewidth", str(width),
        "-draw", f"line {x1},{y1} {x2},{y2}",
        out
    ]
    await run(cmd)
    return f"Drew line on {out}"
```

### 5. `draw_circle`

```python
@server.tool()
async def draw_circle(
    image_path: str,
    cx: int, cy: int,
    radius: int,
    fill: str = "none",
    stroke: str = "#d79921",
    stroke_width: int = 2,
    output_path: str | None = None
) -> str:
    """Draw a circle on an image."""
    validate_path_exists(image_path)
    validate_dimension(radius, "radius")
    validate_color(fill, "fill")
    validate_color(stroke, "stroke")
    out = safe_output_path(image_path, output_path)
    edge_x = cx + radius
    cmd = [
        "magick", image_path,
        "-fill", fill,
        "-stroke", stroke,
        "-strokewidth", str(stroke_width),
        "-draw", f"circle {cx},{cy} {edge_x},{cy}",
        out
    ]
    await run(cmd)
    return f"Drew circle on {out}"
```

### 6. `draw_polygon`

```python
@server.tool()
async def draw_polygon(
    image_path: str,
    points: list[list[int]],
    fill: str = "none",
    stroke: str = "#d79921",
    stroke_width: int = 2,
    output_path: str | None = None
) -> str:
    """Draw a polygon (triangle, arrow, callout, etc.) from a list of [x,y] points."""
    validate_path_exists(image_path)
    validate_color(fill, "fill")
    validate_color(stroke, "stroke")
    if len(points) < 3:
        raise ValueError("Polygon requires at least 3 points")
    out = safe_output_path(image_path, output_path)
    coords = " ".join(f"{x},{y}" for x, y in points)
    cmd = [
        "magick", image_path,
        "-fill", fill,
        "-stroke", stroke,
        "-strokewidth", str(stroke_width),
        "-draw", f"polygon {coords}",
        out
    ]
    await run(cmd)
    return f"Drew polygon on {out}"
```

### 7. `resize`

```python
@server.tool()
async def resize(
    image_path: str,
    width: int,
    height: int,
    output_path: str | None = None
) -> str:
    """Resize an image."""
    validate_path_exists(image_path)
    validate_dimension(width, "width")
    validate_dimension(height, "height")
    out = safe_output_path(image_path, output_path)
    cmd = ["magick", image_path, "-resize", f"{width}x{height}", out]
    await run(cmd)
    return f"Resized to {width}x{height} at {out}"
```

### 8. `crop`

```python
@server.tool()
async def crop(
    image_path: str,
    width: int,
    height: int,
    x: int = 0,
    y: int = 0,
    output_path: str | None = None
) -> str:
    """Crop an image."""
    validate_path_exists(image_path)
    validate_dimension(width, "width")
    validate_dimension(height, "height")
    out = safe_output_path(image_path, output_path)
    cmd = ["magick", image_path, "-crop", f"{width}x{height}+{x}+{y}", "+repage", out]
    await run(cmd)
    return f"Cropped to {width}x{height}+{x}+{y} at {out}"
```

### 9. `composite`

```python
@server.tool()
async def composite(
    base_path: str,
    overlay_path: str,
    x: int = 0,
    y: int = 0,
    output_path: str | None = None
) -> str:
    """Overlay one image on top of another."""
    validate_path_exists(base_path)
    validate_path_exists(overlay_path)
    out = safe_output_path(base_path, output_path)
    cmd = [
        "magick", base_path, overlay_path,
        "-gravity", "None",
        "-geometry", f"+{x}+{y}",
        "-composite", out
    ]
    await run(cmd)
    return f"Composited {overlay_path} onto {base_path} at {out}"
```

### 10. `get_info`

```python
@server.tool()
async def get_info(image_path: str) -> str:
    """Get image dimensions and format."""
    validate_path_exists(image_path)
    cmd = ["magick", "identify", "-format", "%w %h %m", image_path]
    result = await run(cmd, capture=True)
    w, h, fmt = result.strip().split()
    return f"{image_path}: {w}x{h} {fmt}"
```

### 11. `batch_operations`

Executes multiple operations in a single tool call, avoiding LLM round-trips. Stops on first error and returns partial results so the LLM knows exactly which step failed.

> **Excluded from batch:** `cleanup`, `undo`, `list_fonts`, and `get_thumbnail` are excluded from `batch_operations` dispatch. These are session-management or query tools that don't participate in image chaining. Calling them via batch returns "Unknown tool."

```python
# TOOL_DISPATCH is auto-built from server._tool_handlers at startup (see Server Entry Point)
# No manual dict needed — adding @server.tool() in any module auto-registers for batch use

async def _dispatch(tool_name: str, params: dict) -> str:
    fn = TOOL_DISPATCH.get(tool_name)
    if not fn:
        raise ValueError(f"Unknown tool: {tool_name!r}. Available: {', '.join(TOOL_DISPATCH)}")
    return await fn(**params)

@server.tool()
async def batch_operations(
    operations: list[dict],
    image_path: str | None = None
) -> str:
    """Run a sequence of image operations in one call.

    Each operation is a dict with 'tool' (tool name) and 'params' (dict of args).
    If image_path is set, it's used as the implicit input for the first op,
    and each op's output feeds into the next as input.

    For reliable chaining, provide explicit output_path in each step.
    If omitted, the tool's output path is extracted from its result string.
    Stops on first error and returns partial results.
    """
    current_path = image_path
    results = []
    for i, op in enumerate(operations):
        tool_name = op["tool"]
        params = dict(op.get("params", {}))
        # Chain: inject current image into next operation (only for tools that accept it)
        _NO_IMAGE_PATH = {"measure_text", "list_fonts", "gradient", "create_image", "define_grid"}
        if current_path and "image_path" not in params and "base_path" not in params:
            if tool_name not in _NO_IMAGE_PATH:
                params["image_path"] = current_path
        try:
            result = await _dispatch(tool_name, params)
            results.append(f"[{i+1}] {result}")
        except Exception as e:
            results.append(f"[{i+1}] ERROR ({tool_name}): {e}")
            break
        # Track output path for chaining:
        # 1. Explicit output_path in params takes priority
        # 2. Otherwise parse the path from the tool's result string
        if params.get("output_path"):
            current_path = params["output_path"]
        else:
            current_path = _extract_path_from_result(result) or current_path
    return "\n".join(results)

def _extract_path_from_result(result: str) -> str | None:
    """Extract a file path from a tool result string (e.g. 'Created 1920x1080 image at /tmp/.../x.png')."""
    for token in reversed(result.split()):
        if "/" in token or "\\" in token:
            p = Path(token)
            if p.suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".pdf"}:
                return token
    return None
```

### 12. `get_thumbnail`

Returns an MCP `ImageContent` object so clients can render the thumbnail natively, rather than a raw base64 string.

```python
import base64
import uuid
from mcp.types import ImageContent

MAX_THUMB_BYTES = 512_000  # 500KB limit for base64 payload

@server.tool()
async def get_thumbnail(
    image_path: str,
    max_size: int = 512
) -> ImageContent:
    """Return a PNG thumbnail of an image for LLM preview."""
    validate_path_exists(image_path)
    if not (1 <= max_size <= 2048):
        raise ValueError(f"max_size must be 1–2048, got {max_size}")
    thumb_path = str(SAFE_PATH_ROOT / f"_thumb_{uuid.uuid4().hex[:8]}.png")
    try:
        cmd = [
            MAGICK_BIN, image_path,
            "-resize", f"{max_size}x{max_size}>",
            "-quality", "85",
            thumb_path
        ]
        await run(cmd)
        with open(thumb_path, "rb") as f:
            data = f.read()
        if len(data) > MAX_THUMB_BYTES:
            # Progressively reduce both size and quality until it fits
            cur_size = max_size // 2
            for quality in (60, 40, 20):
                cmd = [
                    MAGICK_BIN, image_path,
                    "-resize", f"{cur_size}x{cur_size}>",
                    "-quality", str(quality),
                    thumb_path
                ]
                await run(cmd)
                with open(thumb_path, "rb") as f:
                    data = f.read()
                if len(data) <= MAX_THUMB_BYTES:
                    break
                cur_size = cur_size // 2  # halve again each iteration
            if len(data) > MAX_THUMB_BYTES:
                raise RuntimeError(f"Thumbnail still {len(data)} bytes after reduction; limit is {MAX_THUMB_BYTES}")
        b64 = base64.b64encode(data).decode()
        return ImageContent(type="image", data=b64, mimeType="image/png")
    finally:
        Path(thumb_path).unlink(missing_ok=True)
```

### 13. `add_border`

```python
@server.tool()
async def add_border(
    image_path: str,
    size: int = 10,
    color: str = "#282828",
    output_path: str | None = None
) -> str:
    """Add a uniform border/padding around an image."""
    validate_path_exists(image_path)
    validate_color(color, "color")
    if size < 0:
        raise ValueError(f"size must be >= 0, got {size}")
    out = safe_output_path(image_path, output_path)
    cmd = [
        "magick", image_path,
        "-bordercolor", color,
        "-border", str(size),
        out
    ]
    await run(cmd)
    return f"Added {size}px border on {out}"
```

### 14. `apply_filter`

```python
@server.tool()
async def apply_filter(
    image_path: str,
    filter: str,
    intensity: float = 2.0,
    output_path: str | None = None
) -> str:
    """Apply a filter: blur, sharpen, shadow, grayscale, sepia, or normalize.

    ⚠️ shadow expands the canvas by ~(4 + intensity) pixels in each direction due to -layers merge.
    Downstream tools that assume fixed dimensions should re-check with get_info after applying shadow."""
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
    cmd = ["magick", image_path] + filters[filter] + [out]
    await run(cmd)
    return f"Applied {filter} on {out}"
```

### 15. `list_fonts`

```python
@server.tool()
async def list_fonts(query: str = "") -> str:
    """List available system fonts, optionally filtered by name."""
    if IS_WINDOWS:
        proc = await asyncio.create_subprocess_exec(
            "magick", "-list", "font",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        families = set()
        for line in stdout.decode().splitlines():
            line = line.strip()
            if line.startswith("Family:"):
                families.add(line.split(":", 1)[1].strip())
    else:
        proc = await asyncio.create_subprocess_exec(
            "fc-list", "--format=%{family}\n",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        # fc-list returns comma-separated families per line (e.g. "Noto Sans,Noto Sans Regular")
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
```

### 16. `cleanup`

```python
@server.tool()
async def cleanup() -> str:
    """Remove all generated images and clear in-memory state."""
    p = SAFE_PATH_ROOT
    if not p.is_dir():
        return f"Nothing to clean — {p} does not exist."
    files = [f for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif", "*.bmp", "*.tiff", "*.pdf") for f in p.glob(ext)]
    for f in files:
        f.unlink()
    # Clear in-memory registries that reference now-deleted files
    async with _undo_lock:
        _undo_stack.clear()
    async with _grids_lock:
        _grids.clear()
    return f"Removed {len(files)} file(s) from {p}, cleared undo/grid state"
```

### 17. `draw_arrow`

```python
import math

@server.tool()
async def draw_arrow(
    image_path: str,
    x1: int, y1: int,
    x2: int, y2: int,
    color: str = "#d79921",
    width: int = 2,
    head_size: int = 12,
    output_path: str | None = None
) -> str:
    """Draw a line with an arrowhead pointing from (x1,y1) to (x2,y2)."""
    validate_path_exists(image_path)
    validate_color(color, "color")
    if width < 1:
        raise ValueError(f"width must be >= 1, got {width}")
    if x1 == x2 and y1 == y2:
        raise ValueError("Arrow start and end points must be distinct")
    out = safe_output_path(image_path, output_path)
    # Compute arrowhead triangle points
    angle = math.atan2(y2 - y1, x2 - x1)
    a1 = angle + math.radians(150)
    a2 = angle - math.radians(150)
    hx1, hy1 = int(x2 + head_size * math.cos(a1)), int(y2 + head_size * math.sin(a1))
    hx2, hy2 = int(x2 + head_size * math.cos(a2)), int(y2 + head_size * math.sin(a2))
    cmd = [
        "magick", image_path,
        "-stroke", color, "-strokewidth", str(width), "-fill", color,
        "-draw", f"line {x1},{y1} {x2},{y2}",
        "-draw", f"polygon {x2},{y2} {hx1},{hy1} {hx2},{hy2}",
        out
    ]
    await run(cmd)
    return f"Drew arrow on {out}"
```

### 18. `add_image`

```python
@server.tool()
async def add_image(
    image_path: str,
    overlay_path: str,
    x: int = 0,
    y: int = 0,
    width: int | None = None,
    height: int | None = None,
    output_path: str | None = None
) -> str:
    """Place an external image (logo, icon, screenshot) at a position, optionally resized."""
    validate_path_exists(image_path)
    validate_path_exists(overlay_path)
    out = safe_output_path(image_path, output_path)
    resize_args = []
    if width and height:
        resize_args = ["-resize", f"{width}x{height}"]  # fit-within, preserves aspect ratio
    elif width:
        resize_args = ["-resize", f"{width}x"]
    elif height:
        resize_args = ["-resize", f"x{height}"]
    cmd = [
        "magick", image_path,
        "(", overlay_path, *resize_args, ")",
        "-gravity", "None",
        "-geometry", f"+{x}+{y}",
        "-composite", out
    ]
    await run(cmd)
    return f"Placed {overlay_path} at ({x},{y}) on {out}"
```

### 19. `measure_text`

```python
@server.tool()
async def measure_text(
    text: str,
    font: str = "JetBrainsMono-Nerd-Font",
    size: int = 16,
    weight: str = "regular"
) -> str:
    """Return the bounding box (width, height) of a text string for layout math."""
    if not text:
        return "'': 0x0"
    font_path = await resolve_font(font, weight)
    # Write text to a temp file to avoid label: colon-parsing issues and empty-stdin hangs
    import tempfile, os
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
        stdout, stderr = await proc.communicate()
    finally:
        Path(tmp).unlink(missing_ok=True)
    if proc.returncode != 0:
        raise RuntimeError(f"measure_text error: {stderr.decode()}")
    result = stdout.decode().strip()
    return f"{text!r} at {size}pt: {result}"
```

### 20. `draw_table`

```python
def _sanitize_cell(text: str) -> str:
    """Escape characters that could break ImageMagick -draw syntax."""
    return (text
        .replace("\n", " ").replace("\r", "")
        .replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"'))

@server.tool()
async def draw_table(
    image_path: str,
    x: int, y: int,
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
    output_path: str | None = None
) -> str:
    """Draw a table with headers and rows at a given position."""
    validate_path_exists(image_path)
    out = safe_output_path(image_path, output_path)
    n_cols = len(headers)
    widths = col_widths or [150] * n_cols
    if len(widths) != n_cols:
        raise ValueError(f"col_widths length ({len(widths)}) must match headers length ({n_cols})")
    total_w = sum(widths)
    total_h = row_height * (1 + len(rows))
    font_path = await resolve_font(font, "bold")
    font_path_reg = await resolve_font(font, "regular")
    # Text y uses baseline; offset by ~70% of font_size for visual top-left alignment
    text_y_offset = int(font_size * 0.7)
    # Build command as a proper list — never use .split() on draw strings
    cmd: list[str] = ["magick", image_path]
    # Header background
    cmd += ["-fill", header_bg, "-stroke", "none",
            "-draw", f"rectangle {x},{y} {x+total_w},{y+row_height}"]
    # Header text
    cx = x
    for i, h in enumerate(headers):
        cmd += ["-font", font_path, "-pointsize", str(font_size),
                "-fill", header_fg, "-stroke", "none",
                "-draw", f"text {cx+6},{y+text_y_offset+4} '{_sanitize_cell(h)}'"]
        cx += widths[i]
    # Row text
    for r_idx, row in enumerate(rows):
        ry = y + row_height * (r_idx + 1)
        cx = x
        for c_idx, cell in enumerate(row):
            cmd += ["-font", font_path_reg, "-pointsize", str(font_size),
                    "-fill", cell_fg, "-stroke", "none",
                    "-draw", f"text {cx+6},{ry+text_y_offset+4} '{_sanitize_cell(cell)}'"]
            cx += widths[c_idx]
    # Grid lines — horizontal: top border, header/row separators, bottom border
    # Total rows including header = 1 + len(rows), so we need 1 + len(rows) + 1 = len(rows) + 2 lines
    for r_idx in range(1 + len(rows) + 1):
        ly = y + row_height * r_idx
        cmd += ["-stroke", border_color, "-strokewidth", "1",
                "-draw", f"line {x},{ly} {x+total_w},{ly}"]
    # Grid lines — vertical: left border, column separators, right border
    cx = x
    for w in widths:
        cmd += ["-stroke", border_color, "-strokewidth", "1",
                "-draw", f"line {cx},{y} {cx},{y+total_h}"]
        cx += w
    cmd += ["-stroke", border_color, "-strokewidth", "1",
            "-draw", f"line {x+total_w},{y} {x+total_w},{y+total_h}"]
    cmd.append(out)
    await run(cmd)
    return f"Drew {n_cols}x{len(rows)} table at ({x},{y}) on {out}"
```

### 21. `gradient`

```python
@server.tool()
async def gradient(
    width: int,
    height: int,
    color_from: str = "#282828",
    color_to: str = "#3c3836",
    direction: str = "vertical",
    output_path: str | None = None
) -> str:
    """Create a gradient image. Direction: vertical, horizontal, or radial."""
    validate_dimension(width, "width")
    validate_dimension(height, "height")
    validate_color(color_from, "color_from")
    validate_color(color_to, "color_to")
    out = output_path or str(SAFE_PATH_ROOT / "gradient.png")
    validate_output_path(out)
    if direction == "radial":
        spec = f"radial-gradient:{color_from}-{color_to}"
        cmd = ["magick", "-size", f"{width}x{height}", spec, out]
    elif direction == "horizontal":
        # Build vertical gradient at swapped dimensions, then transpose
        spec = f"gradient:{color_from}-{color_to}"
        cmd = ["magick", "-size", f"{height}x{width}", spec, "-transpose", out]
    else:
        spec = f"gradient:{color_from}-{color_to}"
        cmd = ["magick", "-size", f"{width}x{height}", spec, out]
    await run(cmd)
    return f"Created {direction} gradient at {out}"
```

### 22. `set_opacity`

```python
@server.tool()
async def set_opacity(
    image_path: str,
    opacity: float = 0.5,
    output_path: str | None = None
) -> str:
    """Set the opacity of an image (0.0 = transparent, 1.0 = opaque). Useful before compositing."""
    validate_path_exists(image_path)
    if not (0.0 <= opacity <= 1.0):
        raise ValueError(f"opacity must be 0.0–1.0, got {opacity}")
    out = safe_output_path(image_path, output_path)
    if Path(out).suffix.lower() in {".jpg", ".jpeg"}:
        raise ValueError("JPEG does not support alpha channels. Use .png output for set_opacity.")
    pct = int(opacity * 100)
    cmd = ["magick", image_path, "-alpha", "set", "-channel", "A", "-evaluate", "multiply", str(opacity), "+channel", out]
    await run(cmd)
    return f"Set opacity to {pct}% on {out}"
```

### 23. `undo`

```python
import shutil as _shutil

_undo_stack: dict[str, list[str]] = {}  # image_path -> list of backup paths
_undo_lock = asyncio.Lock()

async def _push_undo(image_path: str) -> None:
    """Save a copy of the current image state before modifying it."""
    p = Path(image_path)
    if not p.is_file():
        return
    async with _undo_lock:
        stack = _undo_stack.setdefault(image_path, [])
        backup = str(SAFE_PATH_ROOT / f"{p.stem}_undo{len(stack)}{p.suffix}")
        _shutil.copy2(image_path, backup)
        stack.append(backup)

@server.tool()
async def undo(image_path: str) -> str:
    """Restore the previous state of an image."""
    async with _undo_lock:
        stack = _undo_stack.get(image_path, [])
        if not stack:
            return f"No undo history for {image_path}"
        backup = stack.pop()
    _shutil.copy2(backup, image_path)
    Path(backup).unlink()
    return f"Restored {image_path} from {backup}"
```

> **Note:** Tools that modify images should call `_push_undo(image_path)` before writing output when `output_path == image_path`. This is opt-in per tool to avoid doubling disk writes on every operation.

> **⚠️ Undo limitations:**
> - The undo stack is **in-memory only** — it is lost when the server restarts.
> - Calling `undo` after a restart returns "No undo history" with no way to recover.
> - Each undo backup is a full file copy, so disk usage grows linearly with undo depth.
> - Consider this a convenience for interactive sessions, not a reliable versioning system.

### 24. `annotate_region`

```python
@server.tool()
async def annotate_region(
    image_path: str,
    x1: int, y1: int,
    x2: int, y2: int,
    label: str,
    highlight_color: str = "#d79921",
    label_color: str = "#ebdbb2",
    font_size: int = 14,
    arrow: bool = False,
    output_path: str | None = None
) -> str:
    """Highlight a region with a box and label. Optionally draw an arrow pointing to it."""
    validate_path_exists(image_path)
    validate_color(highlight_color, "highlight_color")
    validate_color(label_color, "label_color")
    out = safe_output_path(image_path, output_path)
    font_path = await resolve_font("JetBrainsMono-Nerd-Font", "bold")
    # Use -font as a separate flag (not inline in -draw) to handle paths with spaces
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
```

### 25. `convert_format`

```python
@server.tool()
async def convert_format(
    image_path: str,
    format: str = "jpeg",
    quality: int = 90,
    output_path: str | None = None
) -> str:
    """Convert an image to another format (jpeg, webp, pdf, gif, bmp)."""
    validate_path_exists(image_path)
    allowed = {"jpeg", "jpg", "webp", "pdf", "gif", "bmp", "png", "tiff"}
    fmt = format.lower()
    if fmt not in allowed:
        raise ValueError(f"Unsupported format {fmt!r}. Options: {', '.join(sorted(allowed))}")
    if not output_path:
        ext = "jpg" if fmt == "jpeg" else fmt
        stem = Path(image_path).stem
        candidate = str(SAFE_PATH_ROOT / f"{stem}.{ext}")
        # Avoid overwriting input if same format
        if str(Path(image_path).resolve()) == str(Path(candidate).resolve()):
            candidate = str(SAFE_PATH_ROOT / f"{stem}_converted.{ext}")
        output_path = candidate
    validate_output_path(output_path)
    # -quality is meaningful for jpeg/webp/tiff; skip for lossless formats
    quality_formats = {"jpeg", "jpg", "webp", "tiff"}
    quality_args = ["-quality", str(quality)] if fmt in quality_formats else []
    cmd = [MAGICK_BIN, image_path] + quality_args + [output_path]
    await run(cmd)
    return f"Converted to {fmt} at {output_path}"
```

### 26. `define_grid`

> **Status: returns coordinates only.** Tools do not yet accept region names (e.g. `"r0c1"`) as parameter values. The LLM must read the returned coordinate map and pass explicit `x`/`y` values to subsequent tools. Grid-aware parameter resolution is a planned enhancement.

```python
# In-memory grid registry: grid_name -> {regions: {name: {x,y,w,h}}, image_path}
_grids: dict[str, dict] = {}
_grids_lock = asyncio.Lock()

@server.tool()
async def define_grid(
    image_path: str,
    columns: int,
    rows: int,
    margin: int = 20,
    gap: int = 10,
    grid_name: str = "default"
) -> str:
    """Define a named grid over a canvas (does not draw anything).

    Computes a coordinate map of regions named 'r{row}c{col}' (e.g. 'r0c0', 'r1c2').
    Returns the region map so the LLM knows available positions.
    """
    validate_path_exists(image_path)
    info_cmd = ["magick", "identify", "-format", "%w %h", image_path]
    result = await run(info_cmd, capture=True)
    img_w, img_h = map(int, result.strip().split())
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
```

### 27. `diff_images`

```python
@server.tool()
async def diff_images(
    image_path: str,
    image_b: str,
    output_path: str | None = None,
    fuzz: int = 10
) -> str:
    """Compare two images and produce a diff image highlighting differences."""
    validate_path_exists(image_path)
    validate_path_exists(image_b)
    out = output_path or str(SAFE_PATH_ROOT / "diff.png")
    validate_output_path(out)
    # Single call: -metric RMSE writes metric to stderr, diff image to output
    cmd = [
        MAGICK_BIN, "compare",
        "-metric", "RMSE",
        "-fuzz", f"{fuzz}%",
        "-highlight-color", "#fb4934",
        "-lowlight-color", "none",
        image_path, image_b, out
    ]
    # compare exits 1 when images differ (expected), 2+ is a real error
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await asyncio.wait_for(proc.communicate(), timeout=SUBPROCESS_TIMEOUT)
    metric = stderr.decode().strip()
    if proc.returncode >= 2:
        raise RuntimeError(f"ImageMagick compare error: {metric}")
    return f"Diff saved to {out}. RMSE: {metric}"
```

### 28. `flatten`

```python
@server.tool()
async def flatten(
    image_path: str,
    background: str = "white",
    output_path: str | None = None
) -> str:
    """Flatten all layers onto a solid background. Needed when compositing PNGs with transparency."""
    validate_path_exists(image_path)
    validate_color(background, "background")
    out = safe_output_path(image_path, output_path)
    cmd = ["magick", image_path, "-background", background, "-flatten", out]
    await run(cmd)
    return f"Flattened onto {background} at {out}"
```

### 29. `add_text_block`

```python
@server.tool()
async def add_text_block(
    image_path: str,
    text: str,
    x: int, y: int,
    width: int,
    height: int | None = None,
    font: str = "JetBrainsMono-Nerd-Font",
    size: int = 16,
    color: str = "#ebdbb2",
    weight: str = "regular",
    output_path: str | None = None
) -> str:
    """Add word-wrapped multiline text within a bounding box using caption:."""
    validate_path_exists(image_path)
    validate_color(color, "color")
    out = safe_output_path(image_path, output_path)
    font_path = await resolve_font(font, weight)
    # Use caption: pseudo-image for real word-wrapping, then composite onto target
    size_spec = f"{width}x{height}" if height else f"{width}x"
    cmd = [
        "magick", image_path,
        "(", "-background", "none", "-fill", color,
        "-font", font_path, "-pointsize", str(size),
        "-size", size_spec, f"caption:{text}", ")",
        "-gravity", "None",
        "-geometry", f"+{x}+{y}",
        "-composite", out
    ]
    await run(cmd)
    return f"Added text block at ({x},{y}) width={width} on {out}"
```

### 30. `stack_images`

```python
@server.tool()
async def stack_images(
    image_paths: list[str],
    direction: str = "vertical",
    output_path: str | None = None
) -> str:
    """Append multiple images vertically or horizontally."""
    for p in image_paths:
        validate_path_exists(p)
    if len(image_paths) < 2:
        raise ValueError("Need at least 2 images to stack")
    out = output_path or str(SAFE_PATH_ROOT / "stacked.png")
    validate_output_path(out)
    flag = "-append" if direction == "vertical" else "+append"
    cmd = ["magick"] + image_paths + [flag, out]
    await run(cmd)
    return f"Stacked {len(image_paths)} images ({direction}) at {out}"
```

### 31. `add_watermark`

```python
@server.tool()
async def add_watermark(
    image_path: str,
    text: str | None = None,
    watermark_image: str | None = None,
    opacity: float = 0.3,
    gravity: str = "SouthEast",
    output_path: str | None = None
) -> str:
    """Add a text or image watermark at a given gravity position."""
    validate_path_exists(image_path)
    if not text and not watermark_image:
        raise ValueError("Provide either text or watermark_image")
    out = safe_output_path(image_path, output_path)
    if watermark_image:
        validate_path_exists(watermark_image)
        cmd = [
            "magick", image_path,
            "(", watermark_image, "-alpha", "set",
            "-channel", "A", "-evaluate", "multiply", str(opacity), "+channel", ")",
            "-gravity", gravity, "-composite", out
        ]
    else:
        font_path = await resolve_font("JetBrainsMono-Nerd-Font", "regular")
        cmd = [
            "magick", image_path,
            "-font", font_path, "-pointsize", "24",
            "-fill", f"rgba(255,255,255,{opacity})",
            "-gravity", gravity,
            "-annotate", "+10+10", text,
            out
        ]
    await run(cmd)
    return f"Added watermark on {out}"
```

### 32. `rounded_crop`

```python
@server.tool()
async def rounded_crop(
    image_path: str,
    radius: int = 20,
    output_path: str | None = None
) -> str:
    """Crop an image to a rounded rectangle shape using a mask."""
    validate_path_exists(image_path)
    out = safe_output_path(image_path, output_path)
    # Get dimensions
    info_cmd = ["magick", "identify", "-format", "%w %h", image_path]
    result = await run(info_cmd, capture=True)
    w, h = result.strip().split()
    cmd = [
        "magick", image_path,
        "(", "-size", f"{w}x{h}", "xc:none",
        "-draw", f"roundrectangle 0,0 {int(w)-1},{int(h)-1} {radius},{radius}", ")",
        "-compose", "DstIn", "-composite", out
    ]
    await run(cmd)
    return f"Rounded crop (r={radius}) at {out}"
```

### 33. `get_colors`

```python
@server.tool()
async def get_colors(
    image_path: str,
    count: int = 5
) -> str:
    """Extract dominant colors from an image."""
    validate_path_exists(image_path)
    cmd = [
        "magick", image_path,
        "+dither", "-colors", str(count),
        "-unique-colors", "-depth", "8",
        "txt:-"
    ]
    result = await run(cmd, capture=True)
    # Parse txt:- output — skip header, extract hex colors
    colors = []
    for line in result.strip().splitlines()[1:]:
        if "#" in line:
            hex_match = re.search(r"#[0-9A-Fa-f]{6}", line)
            if hex_match:
                colors.append(hex_match.group())
    return f"Dominant colors: {', '.join(colors)}"
```

### 34. `draw_progress_bar`

```python
@server.tool()
async def draw_progress_bar(
    image_path: str,
    x: int, y: int,
    width: int, height: int = 20,
    percent: float = 50.0,
    fill_color: str = "#d79921",
    bg_color: str = "#3c3836",
    border_color: str = "#504945",
    show_label: bool = True,
    output_path: str | None = None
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
        "magick", image_path,
        # Background
        "-fill", bg_color, "-stroke", border_color, "-strokewidth", "1",
        "-draw", f"rectangle {x},{y} {x+width},{y+height}",
        # Fill
        "-fill", fill_color, "-stroke", "none",
        "-draw", f"rectangle {x+1},{y+1} {x+fill_w},{y+height-1}",
    ]
    if show_label:
        font_path = await resolve_font("JetBrainsMono-Nerd-Font", "regular")
        label_y = y + int(height * 0.7)
        cmd += [
            "-font", font_path, "-pointsize", str(max(10, height - 6)),
            "-fill", "white", "-stroke", "none",
            "-draw", f"text {x+4},{label_y} '{int(percent)}%'"
        ]
    cmd.append(out)
    await run(cmd)
    return f"Drew progress bar ({int(percent)}%) on {out}"
```

### 35. `save_state`

```python
@server.tool()
async def save_state(
    image_path: str,
    name: str
) -> str:
    """Save a named checkpoint of an image inside SAFE_PATH_ROOT."""
    validate_path_exists(image_path)
    checkpoint = str(SAFE_PATH_ROOT / f"_checkpoint_{name}.png")
    _shutil.copy2(image_path, checkpoint)
    return f"Saved state '{name}' at {checkpoint}"

@server.tool()
async def restore_state(
    name: str,
    output_path: str | None = None
) -> str:
    """Restore a previously saved named checkpoint."""
    checkpoint = str(SAFE_PATH_ROOT / f"_checkpoint_{name}.png")
    validate_path_exists(checkpoint)
    out = output_path or str(SAFE_PATH_ROOT / f"restored_{name}.png")
    validate_output_path(out)
    _shutil.copy2(checkpoint, out)
    return f"Restored state '{name}' to {out}"
```

## Core Infrastructure

### Command Runner

```python
import asyncio
import shutil
import subprocess

SUBPROCESS_TIMEOUT = 60  # seconds
_subprocess_sem = asyncio.Semaphore(4)  # max concurrent ImageMagick processes

# Detect ImageMagick binary at import time
def _detect_magick_binary() -> str:
    """Find magick (IM7) or convert (IM6) at startup."""
    if shutil.which("magick"):
        return "magick"
    if shutil.which("convert"):
        return "convert"
    raise RuntimeError("ImageMagick not found. Install from https://imagemagick.org/script/download.php")

MAGICK_BIN = _detect_magick_binary()
IS_IM7 = MAGICK_BIN == "magick"

# IM6 subcommand mapping: magick identify → identify, magick compare → compare
_IM6_SUBCOMMANDS = {"identify", "compare", "composite", "montage"}

def _build_cmd(args: list[str]) -> list[str]:
    """Translate a magick-style command to IM6 if needed."""
    if IS_IM7 or not args:
        return args
    # args[0] is "magick", args[1] might be a subcommand
    if len(args) > 1 and args[1] in _IM6_SUBCOMMANDS:
        return [args[1]] + args[2:]  # magick identify ... → identify ...
    return ["convert"] + args[1:]    # magick ... → convert ...

async def run(
    cmd: list[str],
    capture: bool = False,
    allowed_codes: set[int] | None = None,
) -> str:
    """Execute an ImageMagick command with timeout and concurrency cap."""
    cmd = _build_cmd(cmd)

    async with _subprocess_sem:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=SUBPROCESS_TIMEOUT
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError(f"Command timed out after {SUBPROCESS_TIMEOUT}s: {' '.join(cmd[:3])}...")

    ok_codes = allowed_codes or {0}
    if proc.returncode not in ok_codes:
        raise RuntimeError(f"ImageMagick error (exit {proc.returncode}): {stderr.decode()}")

    # Surface warnings from stderr on success
    stderr_text = stderr.decode().strip()
    if capture:
        result = stdout.decode()
        if stderr_text:
            result += f"\n[warning] {stderr_text}"
        return result
    return ""
```

### Font Resolver

```python
import asyncio

_font_cache: dict[tuple[str, str], str] = {}
_font_locks: dict[tuple[str, str], asyncio.Lock] = {}
_font_meta_lock = asyncio.Lock()

async def resolve_font(font_name: str, weight: str = "regular") -> str:
    """Resolve a font name to a file path. Uses fc-match on Linux, magick -list font on Windows."""
    key = (font_name, weight)
    if key in _font_cache:
        return _font_cache[key]

    # Per-key lock prevents duplicate subprocess calls for the same font
    async with _font_meta_lock:
        if key not in _font_locks:
            _font_locks[key] = asyncio.Lock()
        lock = _font_locks[key]

    async with lock:
        # Re-check after acquiring lock
        if key in _font_cache:
            return _font_cache[key]

        style = "Bold" if weight == "bold" else "Regular"

        if IS_WINDOWS:
        # Parse magick -list font for matching font path
        proc = await asyncio.create_subprocess_exec(
            "magick", "-list", "font",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        path = _parse_magick_font_list(stdout.decode(), font_name, style)
    else:
        proc = await asyncio.create_subprocess_exec(
            "fc-match", "--format=%{file}", f"{font_name}:style={style}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        path = stdout.decode().strip()

    if not path:
        raise RuntimeError(f"Font not found: {font_name} {style}")
    _font_cache[key] = path
    return path

def _parse_magick_font_list(output: str, font_name: str, style: str) -> str:
    """Parse 'magick -list font' output to find a matching font file path."""
    current_family = ""
    current_style = ""
    current_glyphs = ""
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("Family:"):
            current_family = line.split(":", 1)[1].strip()
        elif line.startswith("Style:"):
            current_style = line.split(":", 1)[1].strip()
        elif line.startswith("Glyphs:"):
            current_glyphs = line.split(":", 1)[1].strip()
            if font_name.lower() in current_family.lower() and style.lower() in current_style.lower():
                return current_glyphs
    return ""
```

## Server Entry Point

Uses `FastMCP` for decorator-based tool registration. Each tool module exports a `register(server)` function to avoid circular imports — `server.py` creates the `FastMCP` instance and passes it to each module.

```python
import subprocess
from mcp.server.fastmcp import FastMCP

server = FastMCP("mcp-imagemagick")

def _check_imagemagick_version() -> None:
    """Verify ImageMagick 7+ is installed, or detect IM6 fallback."""
    # (see MAGICK_BIN detection in Core Infrastructure)
    if not MAGICK_BIN:
        raise RuntimeError("ImageMagick not found. Install from https://imagemagick.org/script/download.php")

# --- Registration pattern (avoids circular imports) ---
# Each tools/*.py module exports: def register(server: FastMCP) -> None
# which decorates its functions with @server.tool()

from .tools import canvas, text, shapes, composite, convert, layout, info, manage

for module in [canvas, text, shapes, composite, convert, layout, info, manage]:
    module.register(server)

# --- Auto-build dispatch table from registered tools ---
# No manual TOOL_DISPATCH dict — derived from server's registered tools at startup

def _build_dispatch() -> dict[str, callable]:
    """Build tool dispatch table from FastMCP's registered tools."""
    excluded = {"cleanup", "undo", "list_fonts", "get_thumbnail", "batch_operations"}
    return {name: fn for name, fn in server._tool_handlers.items() if name not in excluded}

# Called after all modules register
TOOL_DISPATCH = _build_dispatch()

def main():
    _check_imagemagick_version()
    server.run(transport="stdio")

if __name__ == "__main__":
    main()
```

### Tool module pattern

Each tool module follows this pattern (no circular import):

```python
# tools/canvas.py
from mcp.server.fastmcp import FastMCP
from ..magick import run, validate_dimension, validate_color, validate_output_path, SAFE_PATH_ROOT, MAGICK_BIN

def register(server: FastMCP) -> None:
    @server.tool()
    async def create_image(...) -> str:
        ...

    @server.tool()
    async def gradient(...) -> str:
        ...
```

### Auto-dispatch in batch_operations

```python
async def _dispatch(tool_name: str, params: dict) -> str:
    fn = TOOL_DISPATCH.get(tool_name)
    if not fn:
        raise ValueError(f"Unknown tool: {tool_name!r}. Available: {', '.join(TOOL_DISPATCH)}")
    return await fn(**params)
```

The `TOOL_DISPATCH` dict is built automatically from `server._tool_handlers` after all modules call `register()`. Adding a new `@server.tool()` in any module automatically makes it available in `batch_operations` — no second registration step needed.

## Client Configuration

### Kiro CLI (`~/.kiro/settings.json`)

```json
{
  "mcpServers": {
    "imagemagick": {
      "command": "python",
      "args": ["-m", "mcp_imagemagick.server"],
      "env": {}
    }
  }
}
```

### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "imagemagick": {
      "command": "python",
      "args": ["-m", "mcp_imagemagick.server"],
      "env": {}
    }
  }
}
```

## Dependencies

```toml
# pyproject.toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "mcp-imagemagick"
version = "0.1.0"
requires-python = ">=3.10"
dependencies = [
    "mcp>=1.0.0,<2.0.0",
]

[project.scripts]
mcp-imagemagick = "mcp_imagemagick.server:main"
```

## Workflow Example

How an LLM would use these tools to create the Week 1 lab image — now in just 2 calls instead of 7+:

```
1. batch_operations(image_path=None, operations=[
     {"tool": "create_image", "params": {"width": 1920, "height": 1080, "background": "#282828", "output_path": "/tmp/mcp_imagemagick/lab.png"}},
     {"tool": "draw_rect",    "params": {"x1": 40, "y1": 40, "x2": 1880, "y2": 1040, "fill": "#3c3836", "radius": 12}},
     {"tool": "add_text",     "params": {"text": "Week 1 Lab: DevSecOps", "x": 80, "y": 90, "size": 28, "color": "#d65d0e", "weight": "bold"}},
     {"tool": "draw_line",    "params": {"x1": 80, "y1": 110, "x2": 1840, "y2": 110, "color": "#d79921"}},
     {"tool": "add_text",     "params": {"text": "Exercise 1: ...", "x": 80, "y": 150, "size": 18, "color": "#d79921", "weight": "bold"}},
     {"tool": "add_text",     "params": {"text": "Scenario: ...", "x": 100, "y": 178, "size": 13, "color": "#ebdbb2"}}
   ])
2. get_thumbnail("/tmp/mcp_imagemagick/lab.png")  →  "data:image/png;base64,..."
```

One batch call builds the entire image, then `get_thumbnail` lets the LLM verify the result visually. No shell escaping, no raw ImageMagick CLI syntax, and minimal round-trips.

## Potential Enhancements

- **Templates:** Predefined layouts (table, card, poster) with slot-filling
- **Color palettes:** Built-in named palettes (gruvbox, catppuccin, dracula, nord)
- **SVG support:** Generate SVG and convert to raster
- **Grid-aware tools:** Let tools accept a grid region name instead of raw coordinates

## Estimated Effort

| Task | Time |
|------|------|
| Project scaffolding + MCP boilerplate + IM7 version check | 15 min |
| Input validation + path confinement + color validator | 20 min |
| Command runner (timeout, semaphore, allowed_codes) + platform-aware font resolver | 20 min |
| Core drawing (create, text, text_block, rect, line, circle, polygon, arrow) | 45 min |
| Composite, add_image, add_border, set_opacity, flatten, add_watermark | 30 min |
| Resize, crop, apply_filter (6 filters), convert_format, rounded_crop | 25 min |
| Layout tools (draw_table, define_grid, annotate_region, draw_progress_bar) | 35 min |
| Info tools (get_info, get_thumbnail, list_fonts, diff_images, get_colors) | 25 min |
| measure_text, gradient, stack_images | 20 min |
| batch_operations + dispatch table + path extraction + error handling | 25 min |
| undo + cleanup + save_state/restore_state | 15 min |
| Testing + debugging | 45 min |
| **Total** | **~5.5 hours** |
