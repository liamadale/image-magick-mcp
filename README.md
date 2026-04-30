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
- ImageMagick 7 (preferred) or 6

## Installation

```bash
pip install -e .
```

## Usage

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

## Tools

| Tool | Description |
|------|-------------|
| `create_image` | Create a blank canvas |
| `gradient` | Create a gradient image |
| `add_text` | Add text to an image |
| `add_text_block` | Add word-wrapped multiline text |
| `measure_text` | Get text bounding box dimensions |
| `draw_rect` | Draw a rectangle |
| `draw_line` | Draw a line |
| `draw_circle` | Draw a circle |
| `draw_polygon` | Draw a polygon from points |
| `draw_arrow` | Draw a line with an arrowhead |
| `composite` | Overlay one image on another |
| `add_image` | Place an external image at a position |
| `add_border` | Add border/padding around an image |
| `set_opacity` | Set image opacity |
| `flatten` | Flatten layers onto a solid background |
| `add_watermark` | Add a text or image watermark |
| `resize` | Resize an image |
| `crop` | Crop an image |
| `rounded_crop` | Crop to a rounded rectangle |
| `apply_filter` | Apply blur, sharpen, shadow, grayscale, sepia, or normalize |
| `convert_format` | Convert between image formats |
| `draw_table` | Draw a table with headers and rows |
| `define_grid` | Define a named grid for layout |
| `annotate_region` | Highlight a region with a box and label |
| `draw_progress_bar` | Draw a progress bar |
| `get_info` | Get image dimensions and format |
| `get_thumbnail` | Get a PNG thumbnail for LLM preview |
| `get_colors` | Extract dominant colors |
| `diff_images` | Compare two images |
| `list_fonts` | List available system fonts |
| `stack_images` | Append images vertically or horizontally |
| `batch_operations` | Run multiple operations in one call |
| `save_state` / `restore_state` | Named checkpoints |
| `undo` | Restore previous image state |
| `cleanup` | Remove all generated images |

## License

[MIT](LICENSE)
