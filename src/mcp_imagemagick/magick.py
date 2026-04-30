"""Core infrastructure: validation, command runner, font resolver."""

from __future__ import annotations

import asyncio
import re
import shutil
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SAFE_PATH_ROOT = Path(tempfile.gettempdir()) / "mcp_imagemagick"
SAFE_PATH_ROOT.mkdir(parents=True, exist_ok=True)

IS_WINDOWS = sys.platform == "win32"
SUBPROCESS_TIMEOUT = 60
_subprocess_sem = asyncio.Semaphore(4)

MAX_DIMENSION = 16384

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

# ---------------------------------------------------------------------------
# ImageMagick binary detection
# ---------------------------------------------------------------------------


def _detect_magick_binary() -> str:
    if shutil.which("magick"):
        return "magick"
    if shutil.which("convert"):
        return "convert"
    raise RuntimeError("ImageMagick not found. Install from https://imagemagick.org/script/download.php")


MAGICK_BIN = _detect_magick_binary()
IS_IM7 = MAGICK_BIN == "magick"

_IM6_SUBCOMMANDS = {"identify", "compare", "composite", "montage"}


def _build_cmd(args: list[str]) -> list[str]:
    if IS_IM7 or not args:
        return args
    if len(args) > 1 and args[1] in _IM6_SUBCOMMANDS:
        return [args[1]] + args[2:]
    return ["convert"] + args[1:]


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


def validate_color(value: str, name: str = "color") -> None:
    if _HEX_RE.match(value) or value in _NAMED_COLORS:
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
    resolved = Path(path).resolve()
    if not str(resolved).startswith(str(SAFE_PATH_ROOT.resolve())):
        raise ValueError(f"Output path must be inside {SAFE_PATH_ROOT}: {path}")


def safe_output_path(image_path: str, output_path: str | None, suffix: str = "_out") -> str:
    if output_path:
        validate_output_path(output_path)
        return output_path
    p = Path(image_path)
    return str(SAFE_PATH_ROOT / f"{p.stem}{suffix}{p.suffix}")


def coerce_int(*values: object) -> tuple[int, ...]:
    return tuple(int(v) for v in values)


def _sanitize_cell(text: str) -> str:
    return (text
            .replace("\n", " ").replace("\r", "")
            .replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"'))


# ---------------------------------------------------------------------------
# Command runner
# ---------------------------------------------------------------------------


async def run(
    cmd: list[str],
    capture: bool = False,
    allowed_codes: set[int] | None = None,
) -> str:
    cmd = _build_cmd(cmd)
    async with _subprocess_sem:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=SUBPROCESS_TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError(f"Command timed out after {SUBPROCESS_TIMEOUT}s: {' '.join(cmd[:3])}...")

    ok_codes = allowed_codes or {0}
    if proc.returncode not in ok_codes:
        raise RuntimeError(f"ImageMagick error (exit {proc.returncode}): {stderr.decode()}")

    if capture:
        result = stdout.decode()
        stderr_text = stderr.decode().strip()
        if stderr_text:
            result += f"\n[warning] {stderr_text}"
        return result
    return ""


# ---------------------------------------------------------------------------
# Font resolver
# ---------------------------------------------------------------------------

_font_cache: dict[tuple[str, str], str] = {}
_font_locks: dict[tuple[str, str], asyncio.Lock] = {}
_font_meta_lock = asyncio.Lock()


async def resolve_font(font_name: str, weight: str = "regular") -> str:
    key = (font_name, weight)
    if key in _font_cache:
        return _font_cache[key]

    async with _font_meta_lock:
        if key not in _font_locks:
            _font_locks[key] = asyncio.Lock()
        lock = _font_locks[key]

    async with lock:
        if key in _font_cache:
            return _font_cache[key]

        style = "Bold" if weight == "bold" else "Regular"

        if IS_WINDOWS:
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
