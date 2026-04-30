# ImageMagick MCP Server — Implementation Pass Plan

4 passes to implement the full spec from `image-magick-mcp.md` across kiro-cli sessions without context overflow.

## Pass 1 — Scaffolding + Core Infrastructure + Canvas + Shapes ✅

**Goal:** Establish the entire project skeleton so subsequent passes only add tool modules.

**Files to create/modify:**

- `pyproject.toml` — update to hatchling build with src layout, entry point
- `src/mcp_imagemagick/__init__.py`
- `src/mcp_imagemagick/magick.py` — validation (`validate_color`, `validate_dimension`, `validate_path_exists`, `validate_output_path`, `safe_output_path`, `coerce_int`), `SAFE_PATH_ROOT`, `MAGICK_BIN` detection, IM6 fallback (`_build_cmd`), `run()` with timeout/semaphore, font resolver (`resolve_font`, `_parse_magick_font_list`), `_sanitize_cell`
- `src/mcp_imagemagick/server.py` — FastMCP instance, module registration loop, `_build_dispatch`, `batch_operations`, `_dispatch`, `_extract_path_from_result`, `main()`
- `src/mcp_imagemagick/tools/__init__.py`
- `src/mcp_imagemagick/tools/canvas.py` — `create_image`, `gradient`
- `src/mcp_imagemagick/tools/shapes.py` — `draw_rect`, `draw_line`, `draw_circle`, `draw_polygon`, `draw_arrow`

**Spec sections to read:** Overview, Architecture, Project Structure, Input Validation, Core Infrastructure (Command Runner, Font Resolver), Server Entry Point, Tools 1 (create_image), 3–6 (shapes), 17 (draw_arrow), 21 (gradient), Dependencies.

**Verification:** `uv sync`, `python -c "from mcp_imagemagick.server import server"`, smoke-test `create_image` + one shape tool.

**Tools delivered:** 7 (`create_image`, `gradient`, `draw_rect`, `draw_line`, `draw_circle`, `draw_polygon`, `draw_arrow`)

---

## Pass 2 — Text + Composite + Convert ✅

**Goal:** Add the three largest tool groups covering text rendering, image composition, and format conversion.

**Files to create:**

- `src/mcp_imagemagick/tools/text.py` — `add_text`, `add_text_block`, `measure_text`
- `src/mcp_imagemagick/tools/composite.py` — `composite`, `add_image`, `add_border`, `set_opacity`, `flatten`, `add_watermark`
- `src/mcp_imagemagick/tools/convert.py` — `resize`, `crop`, `apply_filter`, `convert_format`, `rounded_crop`

**Files to modify:**

- `src/mcp_imagemagick/server.py` — add `text`, `composite`, `convert` to registration loop

**Spec sections to read:** Tools 2 (add_text), 7–9 (resize, crop, composite), 13 (add_border), 14 (apply_filter), 18 (add_image), 19 (measure_text), 22 (set_opacity), 25 (convert_format), 28 (flatten), 29 (add_text_block), 31 (add_watermark), 32 (rounded_crop).

**Verification:** Build check, test text rendering, composite overlay, resize, filter application.

**Tools delivered:** 14 (`add_text`, `add_text_block`, `measure_text`, `composite`, `add_image`, `add_border`, `set_opacity`, `flatten`, `add_watermark`, `resize`, `crop`, `apply_filter`, `convert_format`, `rounded_crop`)

---

## Pass 3 — Layout + Info ✅

**Goal:** Add layout helpers (tables, grids, annotations, progress bars) and read-only info tools.

**Files to create:**

- `src/mcp_imagemagick/tools/layout.py` — `draw_table`, `define_grid`, `annotate_region`, `draw_progress_bar`
- `src/mcp_imagemagick/tools/info.py` — `get_info`, `get_thumbnail`, `list_fonts`, `diff_images`, `get_colors`

**Files to modify:**

- `src/mcp_imagemagick/server.py` — add `layout`, `info` to registration loop

**Spec sections to read:** Tools 10 (get_info), 12 (get_thumbnail), 15 (list_fonts), 20 (draw_table), 24 (annotate_region), 26 (define_grid), 27 (diff_images), 33 (get_colors), 34 (draw_progress_bar).

**Verification:** Build check, test `draw_table` with sample data, `get_info` on a generated image, `get_thumbnail` returns ImageContent.

**Tools delivered:** 9 (`draw_table`, `define_grid`, `annotate_region`, `draw_progress_bar`, `get_info`, `get_thumbnail`, `list_fonts`, `diff_images`, `get_colors`)

---

## Pass 4 — Management + Batch + Final Integration

**Goal:** Add state management tools, wire up batch_operations dispatch, run end-to-end tests, finalize README.

**Files to create:**

- `src/mcp_imagemagick/tools/manage.py` — `cleanup`, `undo`, `save_state`, `restore_state`, `stack_images`

**Files to modify:**

- `src/mcp_imagemagick/server.py` — add `manage` to registration loop, verify `TOOL_DISPATCH` excludes `cleanup`/`undo`/`list_fonts`/`get_thumbnail`/`batch_operations`
- `README.md` — final update with full tool table and usage

**Spec sections to read:** Tools 11 (batch_operations), 16 (cleanup), 23 (undo), 30 (stack_images), 35 (save_state/restore_state), Workflow Example.

**Verification:**
- `undo` round-trip: create → modify → undo → verify restored
- `batch_operations` end-to-end: run the spec's workflow example (create canvas → draw rect → add text → get_thumbnail)
- `stack_images` with 2+ generated images
- `cleanup` removes all generated files
- Full import and server startup check

**Tools delivered:** 5 + batch (`cleanup`, `undo`, `save_state`, `restore_state`, `stack_images`, `batch_operations` wiring)

---

## Summary

| Pass | Modules | Tools | Cumulative |
|------|---------|-------|------------|
| 1 | magick, server, canvas, shapes | 7 | 7 |
| 2 | text, composite, convert | 14 | 21 |
| 3 | layout, info | 9 | 30 |
| 4 | manage + batch wiring | 6 | 36 |

Each pass reads ~10–15KB of the 56KB spec (only relevant tool sections), writes 2–3 files, and verifies before finishing — well within context limits.
