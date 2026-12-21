# CamScan — developer notes

For using CamScan see `README.txt`; for hosting and the Datum Labs site, `INTEGRATION.md`.
This file is the map for changing it.

## How it fits together

A Dash/Flask server (`app.py`) serves one page. The page is plain JavaScript modules in
`assets/` (loaded in a fixed order by `app.py`) drawing on a `<canvas>`; the heavy lifting —
detection, tracing, squaring up, building solids — is Python behind small JSON endpoints.

```
photo ─► upload (Dash callback) ─► calibration_core.calibrate_image ─► marker scale, if any
      ─► canvas overlay (calibrationOverlay.js): scale, outline, tidy, measure
             │  /api/trace ──────────► auto_outline.py      (GrabCut, holes, shadow checks)
             │  /api/outline/* ──────► outline_cleanup.py   (Straighten, Refine, Symmetric)
             │  /api/square_up ──────► square_up.py + ruler_check.py
             │  /api/plane ──────────► camera_geometry.py   (raised / sunken face)
      ─► 🧩 views (calib.part3d.js) ─► /api/export/part ─► part_builder.py ─► solid_export.py
                                                                          └─► cad_export.py (STEP/OBJ)
      ─► job store (calib.job.js, IndexedDB) ─► /api/submit (or postMessage when embedded)
```

## Python modules

| File | What it does |
|------|--------------|
| `app.py` | Flask + Dash app: upload callback, landing page, every endpoint, security headers, upload/submission housekeeping. |
| `calibration_core.py` | Finds the printed calibration square and turns it into a scale and a perspective homography; confidence rules. |
| `detect_squares.py`, `edge_finder.py`, `detect_paper.py` | Candidate squares, sub-pixel edges/corners of the marker, sheet-of-paper detection. `EDGE_FINDER_CONFIG` in `edge_finder.py` holds the marker-edge tunables. |
| `camera_geometry.py` | Focal length (EXIF, else assumed, always from the image's long side), working distance, pose, parallax error, homographies for a plane above/below the reference. |
| `auto_outline.py` | One-tap tracing: coarse-to-fine GrabCut seeded by the tap, Area box and "not the part" taps; holes (round ones snap to circles); runaway, background and shadow-jog checks returned as `hint` / `warnings`. |
| `outline_cleanup.py` | Straighten (fit sides, snap to the photo's edges), Refine (fit corner radii), Symmetric. |
| `square_up.py` | Perspective from two edges parallel on the part (the ruler's edges, else the part's long sides); `square_up_from_gravity` from the phone's tilt (a level face, or an upright one facing the camera). |
| `photo_info.py` | What the phone wrote besides the picture: lens (ultra-wide, front), shutter, time taken, make/model, and the gravity direction (an iPhone's maker note, or CamScan's camera's JPEG comment) → `level_deg`, a Top/Side `role_hint`, warnings. Never GPS. Stored as `calib.photo`. |
| `ruler_check.py` | Finds the ruler's edges along the scale line, to sub-pixel, with an error estimate; one-edge recovery; the ruler/taper report. |
| `part_builder.py` | The multi-view 3D part: orient and deskew views, fit their sizes (rescale / stretch / known sizes / chosen view), intersect prisms (manifold3d), hollow a cover, typed ends and cross-section, cavity, print orientation, warnings. |
| `solid_export.py` | Single-outline extrusions and covers, mesh checks (`mesh_report`), `manifold_tris` (weld + sliver repair), binary STL. |
| `cad_export.py` | STEP (AP214 B-rep, one face per flat face) and OBJ writers. |
| `circle_detection.py` | `detect_circles_hough`, `detect_circles_contour` (circularity metrics) and `export_to_dxf(geometry, filename, mm_per_px, image_height_px)` used by `/api/export/dxf`. Circle auto-detection is not wired into the page; the page's circles are drawn by the user. |
| `holes_table.py` | Standard hole sizes per type (clearance, countersink, counterbore, insert, nut, pilot, trim); `lookup`, `suggest` (nearest size, metric wins a tie). Overridable via `data/holes_table.json` or `CAMSCAN_HOLES_TABLE` (bad rows ignored). |
| `hole_features.py` | Typed holes: `normalize_specs` / `normalize_pins` / `normalize_fit_profile` (raise `SpecError`, a `ValueError`), `resolve` (size + `hole_comp_mm`), `adjust_pins` (damped least squares, `|x−x0|² + 1e6·Σg²`; a set that won't settle keeps the traced centres and flags `kept`), cutters (countersink, counterbore, nut trap, slots) and bosses. |
| `fit_profile.py` | Printer fit profiles in `data/fit_profiles.json` (or `CAMSCAN_FIT_PROFILES`; `data/` is gitignored); built-in Default (hole comp 0.2 mm); the fit coupon. Shrink −2…3 %, inside `hole_features.SHRINK_RANGE`. |
| `fitcheck.py` | Hole checks from `build_part(..., features=True)`: `pattern_for_view`, a hand-written 1:1 PDF (u right, v up, 72/25.4 pt per mm, tiled, `MAX_PAGES` = 60), SVG in mm, and the ring-and-bar hole plate (MST bars). Honours the view's photo flip and a mirrored twin. |
| `part_split.py` | Splits the print-oriented part into bed-sized pieces (auto or typed cuts, clear of holes and bosses; across and lengthwise), with joints (joining tab, pins, flat), seam relief, the ZIP and ASSEMBLY.txt. Cuts are in as-traced mm from X-min (Y-min for lengthwise); pieces numbered from the left of the Top view. `MAX_FOOTPRINT_MM` 3000, `MAX_JOINER_MM` 6000. Pin holes from `pin_hole_d` (profile slip for printed/filament pins, snug for steel). |
| `photo_guide.py` | The customer photo guide page served at `/guide`. |
| `tools/job_report.py` | Summarises downloaded diagnostics (`job_done`, `fit_outcome`, `truth`, `truth_part`) per job type. |
| `event_log.py` | The diagnostics log: one JSON line per event in `logs/camscan-events.jsonl` (no photos), capped; the `_logged` decorator in `app.py` writes one per endpoint call. |
| `tools/make_marker.py` | Generates the printable marker (`markers/`). |
| `tools/make_wallet_card.py` | Generates the fold-over wallet marker card (`markers/camscan-wallet-card.svg`, served at `/markers/`). |

## Endpoints

All take and return JSON unless noted; bad input is a 4xx with a reason, never a 500.

| Route | Purpose |
|-------|---------|
| `POST /api/trace` | Trace the part at a tap (Area box, fg/bg taps, exclude boxes). |
| `POST /api/outline/straighten` | `mode`: `straighten` or `refine`. |
| `POST /api/outline/symmetric` | Average an outline with its mirror image. |
| `POST /api/square_up` | Perspective from the ruler's edges (crop sent as `ruler_image`), the phone's tilt (`gravity`, reference `phone`; no outline needed) or the part's sides. |
| `POST /api/plane` | Homography for a face above/below the marker plane. |
| `POST /api/export/part` | Build the multi-view part; `preview: true` for the dialog, else `format`: `stl` / `step` / `obj` (file response); `align: true` for ✨ Line up (`part_builder.auto_align`); `open_side: top` for a tray. |
| `POST /api/square_up` (height) | Also takes `height_mm`; returns `H` at that face plus `H_ruler`, `plane_distance_mm`, `applied_height_mm`, `height_change_pct`, `height_reason`. `/api/plane` has a `px_to_mm` mode for a squared scale. |
| `GET /api/holes/table` | The hole-size table, per type, and the suggestion rule. |
| `GET/POST /api/fit/profiles` | List / save / delete printer fit profiles. |
| `POST /api/fit/coupon` | The fit coupon STL. |
| `POST /api/fitcheck` | One view's holes as `kind`: `pdf` / `svg` / `plate`, from the same body as `/api/export/part` plus `view`, `paper`, `mirror`. |
| `GET /guide` | Customer photo guide. |
| `POST /api/export/stl` | A single extruded outline (or cover) as STL, or `format`: `step` / `obj`. |
| `POST /api/export/dxf` | DXF of the measurements (needs ezdxf). |
| `POST /api/submit` | Save (and e-mail) a multi-view submission. |
| `GET /uploads/<name>` | The uploaded photos and their `.calibration.json`. |
| `POST /api/log`, `GET /api/log/recent` | The page's events into the diagnostics log; the server's recent events back (off with `CAMSCAN_LOG_READ=0`). |
| `POST /api/calibrate` | Calibrate a photo without opening it (the extras of a multi-photo pick); nothing is saved. Like an upload, the result carries `calib.photo` (photo_info.py). |
| `GET /markers/<name>` | The printable markers (`camscan-*.svg` / `.png` only). |

## JavaScript modules (`assets/`)

| File | What it does |
|------|--------------|
| `calibrationOverlay.js` | The overlay: modes, scale (line / rectangle / marker), tracing requests, Tidy actions, Square up, undo/redo, toasts, restore state. |
| `calib.ui.enhanced.js` | Toolbar, tool rail, context buttons (Tidy ▾, ⋯ More), Set-scale chooser, coach, Settings sheet. |
| `calib.part3d.js` | 🧩 view assignment, the Build 3D part dialog, its 3D canvas and the request it sends. |
| `calib.job.js` | The job: photos + 3D views in IndexedDB (localStorage fallback), autosave, side switcher, Save/Load job, submission. |
| `calib.simple.js` | Simple mode's guided card. |
| `calib.guided.js` | Guided build: one card walks the job's photos as Top/Side/End — scale check, Trace in hand, "Use as …" — then Build with ✨ Line up (`window.CalibGuided`). |
| `calib.log.js` | The page's diagnostics log (user actions, errors), posted to `/api/log`; Settings → Download diagnostics (`window.CalibLog`). |
| `calib.batch.js` | Several photos at once: the first of a multi-photo pick (or drop) opens, the rest are calibrated via `/api/calibrate` and stored in the job (`window.CalibBatch`). |
| `calib.capture.js` | 📷 Camera + level: getUserMedia + DeviceOrientation, a live bullseye/horizon level, the gravity written into each JPEG as a `camscan:` comment; photos handed over like a multi-photo pick; ⏱ Auto shutter, torch, wake lock, a full-resolution still (ImageCapture, turned to match the video frame by correlation) where offered (`window.CalibCapture`). Needs https. |
| `calib.check.js` | ✓ Real size (a length, a hole, or the built part against calipers → `truth` / `truth_part` log events with the scale's provenance) and 📱 Phone check (https, sensor, camera, a two-way flat level test whose sensor offset is kept in `camscan.levelZero`) (`window.CalibCheck`). |
| `calib.holes.js` | 🔩 Holes, 📏 Hole spacing, the Hole pattern role and ◠ rounding in the build dialog. Specs are keyed by annotation id (`v.hole_spec`, `v.pins`, `v.hole_ids`; each stores its centre so `rekey()` can re-match after a re-trace or drop it; a lost pin end becomes `'gone:<id>'`) and turned into index-aligned `hole_specs` in `viewSpec` (`window.CalibHoles`). |
| `calib.fit.js` | ⚙️ → 🎯 Printer fit (profiles, coupon, Enter results) and the "📄 Check the holes" section; `CalibFit.active()` gives the `fit_profile` and bed `calib.part3d.js` sends (`window.CalibFit`). |
| `calib.split.js` | ✂ Split in the Build dialog: cuts, joints, the ZIP download; settings in `part3d.opts.split` (`window.CalibSplit`). |
| `calib.jobdone.js` | ✅ Job done: the `job_done` / `fit_outcome` log events. |
| `calib.quick.js` | Quick measure: one screen of lengths and hole diameters with their ± (`window.CalibQuick`). |
| `calib.export.js` | PNG, JSON, CSV, DXF request, SVG. |
| `calib.viewport.js`, `calib.gestures.js` | Image↔canvas mapping and zoom; pointer/pinch gestures. |
| `calib.annotations.js`, `calib.measure.js`, `calib.geometry.js`, `calib.units.js` | Annotation store and hit tests; perspective-aware lengths/areas; geometry helpers (homographies); units. |
| `calib.draw.js`, `calib.circles.js` | Drawing helpers and label placement; circle fitting (`fitCircleFromPoints`), drawing and JSON. |

`window.CalibJob`, `window.CalibPart3D`, `window.CalibToast` and each `.cal-view`'s
`__overlay` are the seams between modules (and what the browser tests drive).

## Tests and CI

```
pip install -r requirements.txt -r requirements-dev.txt
python tests/smoke_test.py            # broad, fast: geometry, endpoints, exports, rules
python tests/unit_<topic>.py          # focused checks, one script each
python tests/test_<topic>_e2e.py      # real browser (Playwright + Chromium)
```

- Every new check prints `[PASS]/[FAIL] <name> — <detail>`; unit scripts end with
  `UNIT_RESULT: PASS|FAIL`, browser suites with `E2E_RESULT: PASS|FAIL|SKIP`.
- Browser suites start their own server on `CAMSCAN_E2E_PORT` (each has a default; give
  each a different port to run them side by side) and SKIP without a browser unless
  `CAMSCAN_E2E_REQUIRE=1`, which CI sets.
- Tests use synthetic images. Never commit customer photos.
- CI (`.github/workflows/ci.yml`): flake8 `--select=F`, `node --check` on every asset,
  `tests/check_line_endings.py`, the smoke suite, every `tests/unit_*.py`, every
  `tests/test_*_e2e.py`.

## Conventions

- **Line endings.** The repo mixes CRLF and LF with no `.gitattributes`.
  `calibrationOverlay.js`, `calib.draw.js`, `calib.circles.js`, `calib.viewport.js`,
  `calib.gestures.js` and `calib.annotations.js` are CRLF. Edit them in a way that keeps CRLF
  (a text-mode rewrite converts the file and buries the change);
  `tests/check_line_endings.py <base>` fails a change that flips a file's endings.
- **Comments say why**, usually with the measurement that motivated the code ("on the
  customer's step-pad photo, …"). Keep that style; it is how the next change avoids
  undoing a fix.
- **Untrusted input everywhere.** Every endpoint validates shapes, finiteness and sizes and
  bounds the work a request can cause (see the smoke checks for the limits).
- **Units.** Server geometry is in mm; overlay coordinates are image pixels of the photo as
  loaded (a reopened job's photo is downscaled, with its scale and annotations scaled by the
  same factor).

## Typed holes and the part request

- `app._part_request(data)` is the one parser for `/api/export/part` and `/api/fitcheck`: it
  returns `build_part`'s keyword arguments or raises `ValueError` (a 400). A part that can't
  be made is a 422 with a reason.
- Per view: `hole_specs` (index-aligned with `holes`: `type`, `size`, `d_mm`, `depth_mm`,
  `from` near|far, `slot {dir, travel_mm}`, `boss`), `pins` (`{a, b, mm}`), `round_mm`,
  `fillet_mm`. `views.pattern` is a traced hole pattern with `target`, `rot`, flips, `dx_mm`,
  `dy_mm`. Top level: `fit_profile`, `features: true`.
- Near face with no flips: Top = Z max, Side = Y min, End = X max; one flip swaps it. Each
  hole starts at the first material its axis meets.
- Typed holes, pins or a pattern send a Top-only cover through `_hollow`, not
  `solid_export.build_shell`, so plain holes there lose `build_shell`'s automatic bosses.
  Bosses are clipped to the part minus the cavity.
- `info.features` (every hole: `role, src, i, u, v, d_measured, d_nominal, d_cut, type, size,
  slot, depth_mm, from, boss, moved_mm`), `info.pins`, `info.feature_outlines`,
  `info.view_mirror`, `info.mirror_u_mm`, `info.shrink`. Shrink scales the STL only.
- `app._part_info_header` keeps `X-CamScan-Info` under about 6000 characters (first 8
  warnings + `warnings_more`, features trimmed, `features_more`).
- manifold3d 4: `Mesh.merge()` returns a merged copy rather than merging in place.

### Square up height, chamfer, pins, split

- Square up + face height: Square up's scale `s` is the perpendicular camera-to-ruler-plane
  distance D (mm, for the focal length used); a parallel face at height h is
  `diag(k,k,1)·H` with `k = (D−h)/D` (`camera_geometry.homography_mm_at_height`). The overlay
  keeps `plane_mm`, `plane_distance_mm` and `sq_id` on the squared reference, so either order,
  undo and reload give the same result.
- Bed chamfer: `fit_profile.bed_chamfer_mm` / request `bed_chamfer_mm`, STL only
  (`solid_export.bed_chamfer_plan` / `bed_chamfer`, reduced where walls are thin); cut before
  splitting, so a cut face that lands on the bed gets none. `info.bed_chamfer_mm`.
- Hole type `pin` with `fit` slip|snug|press: `d_cut = d + profile.<fit>_mm`, no `hole_comp_mm`.
- Plain holes on a Top-only cover keep `build_shell`'s posts (`_plain_posts`) when typed holes
  send it through `_hollow`, unless `boss:false`; `info.auto_posts`.
- `/api/export/part` `split`: every preview returns `info.split_plan`; with `enabled`,
  `info.split` and `preview.split`; `format: zip` downloads. A refusal is
  `info.split.ok=false` on a preview and a 422 on the ZIP (`refused`, or `blocked` +
  `try_cuts`).
- Calibration markers carry `unverified_reason` (`round`, `pattern`, `small`); unverified ones
  are never applied and the chooser asks. `/api/trace` takes `mm_per_px`, ignores holes under
  2.5 mm, removes the ruler's holes, finds small holes before the clean-up close, and returns
  `holes_ignored`, `holes_missed`, `ruler_holes_removed`.
- Tests that start the server read `data/fit_profiles.json` unless `CAMSCAN_FIT_PROFILES`
  points elsewhere; a saved profile with shrink or a bed size changes their numbers, so run
  the suite with `CAMSCAN_FIT_PROFILES=/tmp/none.json` on a machine that has profiles.

## Debugging

| Variable | Effect |
|----------|--------|
| `CAMSCAN_DEBUG=1` | Verbose marker-edge logging (`edge_finder.py`). |
| `CAMSCAN_DEBUG_IMAGES=1` | Annotated detection images in `./debug_out`. |
| `CALIB_EDGE_MM` | Default printed marker size at upload. |

Deployment limits (`MAX_CONTENT_LENGTH_BYTES`, `MAX_IMAGE_PIXELS`, `MAX_UPLOAD_*`,
`MAX_SUBMISSIONS_BYTES`, `FRAME_ANCESTORS`, `SUBMIT_TO`, `SMTP_*`) are in `README.txt` and
`INTEGRATION.md`.
