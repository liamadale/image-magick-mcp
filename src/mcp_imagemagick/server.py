"""MCP server entry point: FastMCP instance, tool registration, batch dispatch."""

from __future__ import annotations

from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .magick import MAGICK_BIN
from .tools import canvas, composite, convert, info, layout, manage, shapes, text

server = FastMCP("mcp-imagemagick")

# Register tool modules
for module in [canvas, shapes, text, composite, convert, layout, info, manage]:
    module.register(server)

# ---------------------------------------------------------------------------
# Batch dispatch
# ---------------------------------------------------------------------------

_BATCH_EXCLUDED = {"cleanup", "undo", "list_fonts", "get_thumbnail", "batch_operations"}
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".pdf"}
_NO_IMAGE_PATH = {"measure_text", "list_fonts", "gradient", "create_image", "define_grid"}


def _build_dispatch() -> dict:
    return {name: tool.fn for name, tool in server._tool_manager._tools.items() if name not in _BATCH_EXCLUDED}


def _extract_path_from_result(result: str) -> str | None:
    for token in reversed(result.split()):
        if "/" in token or "\\" in token:
            if Path(token).suffix in _IMAGE_EXTENSIONS:
                return token
    return None


async def _dispatch(tool_name: str, params: dict) -> str:
    fn = TOOL_DISPATCH.get(tool_name)
    if not fn:
        raise ValueError(f"Unknown tool: {tool_name!r}. Available: {', '.join(TOOL_DISPATCH)}")
    return await fn(**params)


@server.tool()
async def batch_operations(
    operations: list[dict],
    image_path: str | None = None,
) -> str:
    """Run a sequence of image operations in one call.

    Each operation is a dict with 'tool' and 'params'.
    If image_path is set, it chains through each operation.
    Stops on first error and returns partial results.
    """
    current_path = image_path
    results: list[str] = []
    for i, op in enumerate(operations):
        tool_name = op["tool"]
        params = dict(op.get("params", {}))
        if current_path and "image_path" not in params and "base_path" not in params:
            if tool_name not in _NO_IMAGE_PATH:
                params["image_path"] = current_path
        try:
            result = await _dispatch(tool_name, params)
            results.append(f"[{i + 1}] {result}")
        except Exception as e:
            results.append(f"[{i + 1}] ERROR ({tool_name}): {e}")
            break
        if params.get("output_path"):
            current_path = params["output_path"]
        else:
            current_path = _extract_path_from_result(result) or current_path
    return "\n".join(results)


TOOL_DISPATCH = _build_dispatch()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    if not MAGICK_BIN:
        raise RuntimeError("ImageMagick not found.")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
