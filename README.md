# ImageMagick MCP Server

A Python-based MCP server that exposes ImageMagick operations as structured tools, enabling LLMs to generate and manipulate images through typed parameters instead of raw shell commands.

```
LLM (Claude, etc.)
    ↕ JSON-RPC over stdio
MCP Server (Python)
    ↕ subprocess calls
ImageMagick (magick)
```

## Requirements

- Python 3.10+
- [uv](https://docs.astral.sh/uv/)
- ImageMagick 7 (preferred) or 6

## Installation

```bash
uv sync
```

## Usage

### Kiro CLI (`~/.kiro/settings.json`)

```json
{
  "mcpServers": {
    "imagemagick": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/image-magick-mcp", "python", "-m", "mcp_imagemagick.server"],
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
      "command": "uv",
      "args": ["run", "--directory", "/path/to/image-magick-mcp", "python", "-m", "mcp_imagemagick.server"],
      "env": {}
    }
  }
}
```

## Tools (36 total)

### Canvas

| Tool | Description |
|------|-------------|
| `create_image` | Create a blank canvas with a background color |
| `gradient` | Create a gradient image (vertical, horizontal, or radial) |

### Shapes

| Tool | Description |
|------|-------------|
| `draw_rect` | Draw a rectangle (filled or outline, optional rounded corners) |
| `draw_line` | Draw a line |
| `draw_circle` | Draw a circle |
| `draw_polygon` | Draw a polygon from a list of points |
| `draw_arrow` | Draw a line with an arrowhead |

### Text

| Tool | Description |
|------|-------------|
| `add_text` | Add text at a position (top-left origin) |
| `add_text_block` | Add word-wrapped multiline text within a bounding box |
| `measure_text` | Get text bounding box dimensions for layout math |

### Composite

| Tool | Description |
|------|-------------|
| `composite` | Overlay one image on top of another |
| `add_image` | Place an external image at a position, optionally resized |
| `add_border` | Add uniform border/padding around an image |
| `set_opacity` | Set image opacity (0.0–1.0) |
| `flatten` | Flatten layers onto a solid background |
| `add_watermark` | Add a text or image watermark |

### Convert

| Tool | Description |
|------|-------------|
| `resize` | Resize an image |
| `crop` | Crop an image |
| `rounded_crop` | Crop to a rounded rectangle shape |
| `apply_filter` | Apply blur, sharpen, shadow, grayscale, sepia, or normalize |
| `convert_format` | Convert between image formats (jpeg, webp, png, pdf, etc.) |

### Layout

| Tool | Description |
|------|-------------|
| `draw_table` | Draw a table with headers and rows |
| `define_grid` | Define a named grid for layout coordinate math |
| `annotate_region` | Highlight a region with a box and label |
| `draw_progress_bar` | Draw a progress bar with percentage fill |

### Info

| Tool | Description |
|------|-------------|
| `get_info` | Get image dimensions and format |
| `get_thumbnail` | Get a PNG thumbnail as MCP ImageContent for LLM preview |
| `get_colors` | Extract dominant colors from an image |
| `diff_images` | Compare two images and produce a diff highlight |
| `list_fonts` | List available system fonts |

### Management

| Tool | Description |
|------|-------------|
| `stack_images` | Append images vertically or horizontally |
| `batch_operations` | Run multiple operations in one call (chains image paths) |
| `save_state` | Save a named checkpoint of an image |
| `restore_state` | Restore a previously saved checkpoint |
| `undo` | Restore previous image state |
| `cleanup` | Remove all generated images and clear state |

## Batch Operations

`batch_operations` chains multiple tools in a single call, avoiding LLM round-trips. Each operation's output path feeds into the next as input.

```json
{
  "tool": "batch_operations",
  "params": {
    "operations": [
      {"tool": "create_image", "params": {"width": 1920, "height": 1080, "background": "#282828", "output_path": "/tmp/mcp_imagemagick/slide.png"}},
      {"tool": "draw_rect", "params": {"x1": 40, "y1": 40, "x2": 1880, "y2": 1040, "fill": "#3c3836", "radius": 12}},
      {"tool": "add_text", "params": {"text": "Hello World", "x": 80, "y": 90, "size": 28, "color": "#d79921", "weight": "bold"}}
    ]
  }
}
```

Excluded from batch: `cleanup`, `undo`, `list_fonts`, `get_thumbnail`.

## Output

All generated images are written to a temp directory (`/tmp/mcp_imagemagick/` on Linux/macOS). Use `cleanup` to remove them.

## License

[MIT](LICENSE)
