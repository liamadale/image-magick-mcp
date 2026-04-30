"""Management tools: cleanup, undo, save_state, restore_state, stack_images."""

from __future__ import annotations

import asyncio
import shutil as _shutil

from mcp.server.fastmcp import FastMCP

from ..magick import SAFE_PATH_ROOT, run, validate_output_path, validate_path_exists
from .layout import _grids, _grids_lock

_undo_stack: dict[str, list[str]] = {}
_undo_lock = asyncio.Lock()


async def _push_undo(image_path: str) -> None:
    """Save a copy of the current image state before modifying it."""
    from pathlib import Path

    p = Path(image_path)
    if not p.is_file():
        return
    async with _undo_lock:
        stack = _undo_stack.setdefault(image_path, [])
        backup = str(SAFE_PATH_ROOT / f"{p.stem}_undo{len(stack)}{p.suffix}")
        _shutil.copy2(image_path, backup)
        stack.append(backup)


def register(server: FastMCP) -> None:
    @server.tool()
    async def cleanup() -> str:
        """Remove all generated images and clear in-memory state."""
        if not SAFE_PATH_ROOT.is_dir():
            return f"Nothing to clean — {SAFE_PATH_ROOT} does not exist."
        exts = ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif", "*.bmp", "*.tiff", "*.pdf")
        files = [f for ext in exts for f in SAFE_PATH_ROOT.glob(ext)]
        for f in files:
            f.unlink()
        async with _undo_lock:
            _undo_stack.clear()
        async with _grids_lock:
            _grids.clear()
        return f"Removed {len(files)} file(s) from {SAFE_PATH_ROOT}, cleared undo/grid state"

    @server.tool()
    async def undo(image_path: str) -> str:
        """Restore the previous state of an image."""
        from pathlib import Path

        async with _undo_lock:
            stack = _undo_stack.get(image_path, [])
            if not stack:
                return f"No undo history for {image_path}"
            backup = stack.pop()
        _shutil.copy2(backup, image_path)
        Path(backup).unlink()
        return f"Restored {image_path} from {backup}"

    @server.tool()
    async def save_state(image_path: str, name: str) -> str:
        """Save a named checkpoint of an image."""
        validate_path_exists(image_path)
        checkpoint = str(SAFE_PATH_ROOT / f"_checkpoint_{name}.png")
        _shutil.copy2(image_path, checkpoint)
        return f"Saved state '{name}' at {checkpoint}"

    @server.tool()
    async def restore_state(name: str, output_path: str | None = None) -> str:
        """Restore a previously saved named checkpoint."""
        checkpoint = str(SAFE_PATH_ROOT / f"_checkpoint_{name}.png")
        validate_path_exists(checkpoint)
        out = output_path or str(SAFE_PATH_ROOT / f"restored_{name}.png")
        validate_output_path(out)
        _shutil.copy2(checkpoint, out)
        return f"Restored state '{name}' to {out}"

    @server.tool()
    async def stack_images(
        image_paths: list[str],
        direction: str = "vertical",
        output_path: str | None = None,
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
