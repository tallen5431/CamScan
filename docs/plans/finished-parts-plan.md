<!-- Drafted 2026-12-20 from a code map, web research on phone data and custom-part jobs, three competing drafts, a claim check and a completeness review. Items marked 'to confirm' still need a real-device or real-print check. -->

# CamScan: from photos to finished parts (merged plan)

## 0. Revised after the owner's answers (read this first)

**What the answers said:**
- **Jobs:** mostly car parts, and a wide mix: the running-board step pad, hub-cap inserts, spa-nozzle parts.
- **Where the time goes:** getting the fit right. On the last job a test part had to go to the customer to check that the holes lined up with the mounting points on the truck's steel step.
- **How customers send things:** photos by email or text. Some own calipers, and some can post the part in.
- **Hardware:** the PC has an NVIDIA GPU. There is no Mac.
- **Not answered yet:** STEP files (not ticked, so customers get printed parts); public vs tailnet (not ticked); printers, materials and fasteners.

**What changes:**
1. **Matching mounting holes becomes the core of Stage 1.** Fit is the bottleneck, and the hardest fit is a hole pattern on a part the owner never sees: the customer's steel step. New and promoted items, ahead of everything else:
   - **H1. Hole pattern from the mating part.**
     - Trace the mounting holes from a photo with a tape or ruler laid flat against the mounting face.
     - Better still, the customer does a **paper rubbing or tracing** of the mounting face (paper taped on, pencil rubbed over the holes) with a ruler drawn or laid on the paper, then photographs it flat or scans it. The paper is flat, so there is no height or tilt error, and it records the true hole centres.
     - **Typed centre-to-centre distances** from a tape or calipers adjust the traced centres by least squares (moved up from 2.8). Each hole shows its ± and whether it is pinned.
   - **H2. Fit-check before the real part** (promoted from 1.11). One click exports:
     - a **1:1 printable PDF** of the hole pattern with a 100 mm check bar, which the customer can print at home and hold against the step. This replaces the mailed test part on many jobs.
     - a **thin printed hole plate** (2 mm, holes and outline only): minutes to print and cheap to post when paper isn't trusted.
   - **H3. Slots and car-trim holes.**
     - Holes can be **slotted** in one direction, with a chosen amount of travel, so a pattern measured within ±1-2 mm still bolts up. This is the standard trick for car parts.
     - Add **push-pin trim rivets and clip holes** (common 6-9 mm sizes) to the hole-size table, along with **screw bosses**.
2. **Templates shrink.** The jobs vary too much for a template library. Keep only generic generators: turned parts (revolve), a flat hole plate, and spacers. Drop 2.7's preset list.
3. **Turned parts and large threads move up to early Stage 2.** Hub-cap inserts and spa-nozzle parts are mostly turned shapes, so revolve from a side photo (2.6) moves to the front of Stage 2. A **coarse-thread generator** is added for spa fittings. Large threads print fine; only fine threads under about M8 stay on the skip list. Size it from calipers (outside diameter) and a thread-pitch gauge, or from counting threads against the ruler, plus the fit profile.
4. **Posted-in parts get an owner bench capture.** When the part comes to the owner:
   - calipers plus the in-app camera on a printed mat;
   - optionally a flatbed scan of flat parts.

   With an NVIDIA GPU, **COLMAP photogrammetry** (BSD licence, CUDA) of a posted-in part becomes a realistic Stage 3 for curved covers. It runs on the owner's PC, as a reference body only.
5. **Intake follows the email workflow, not a public page.** Stage 1's intake kit becomes:
   - a **customer photo guide** (a one-page PDF or image to send in reply, no CamScan needed): reference flat on the mounting face, straight-on shots, the rubbing method, and "caliper these 2-4 sizes";
   - a printable reference sheet.

   Emailed photos are triaged when uploaded: was a reference found, is it big enough, did EXIF survive, was it downsized? A public customer page and its login wait until the owner wants one.
6. **Lower priority:** analytic STEP faces (2.1), since customers get printed parts and the owner's Fusion touch-ups shrink as features arrive. Also lower: the quote and job board (2.13). Keep the email inbox (3.7) as a later convenience.

**Revised Stage 1 order:**
1. H1 hole pattern from the mating part, with circles staying circles (1.4) and typed sizes (1.5).
2. H2 fit-check exports (1:1 PDF and thin plate).
3. H3 slots, car-trim holes and screw bosses (with 1.7 hole types and 1.8 bosses).
4. Printer fit profile and shrink (1.6).
5. Customer photo guide, the rubbing method, and emailed-photo triage (a slimmed 1.13 plus part of 2.14).
6. A light job log (1.1): Fusion minutes, test parts sent, whether it fit.
7. Square up together with the height correction (1.12), rounded corners and a bed chamfer (1.9), STEP for Extrude (1.10).

**Still open:** printers, materials and stocked fasteners (needed for the fit profile and hole table); whether CamScan will ever face customers directly; whether there is a flatbed scanner.

---

## 1. Scores

| Plan | Hours per job | Accuracy gain | Feasible on iPhone web + PC | Effort realism | Grounded in code | Overall |
|---|---|---|---|---|---|---|
| A. Finished-part-first | 9 | 7 | 9 | 8 | 9 | **8.4** |
| B. Capture and accuracy first | 5 | 9 | 6 | 6 | 7 | 6.6 |
| C. Throughput-first (intake, templates, quote) | 8 | 6 | 8 | 7 | 8 | 7.4 |

**Why Plan A is the spine:** it goes straight at the Fusion steps that eat the time: holes, bosses, rounds, fits, orientation, splits and editable STEP. Its key code facts were checked and hold:
- the tracer already returns true circles (`auto_outline.py:1184`);
- manifold3d keeps track of which input solid each triangle came from (`run_original_id`);
- `_hollow` has no bosses;
- STEP is written as flat faces only.

Plan C adds the intake and template work. Plan B adds the cheap accuracy fixes and the later capture work.

**Hard gate:** build Stage 1. Then log about 10 real jobs and rank Stage 2 and 3 from `job_report` before building them.

---

## 2. What extra data helps (ranked)

| # | Data | What it fixes | Works on iPhone web? | Effort | Verdict |
|---|---|---|---|---|---|
| 1 | **Caliper sizes**, typed and pinned to features (bore, hole spacing, across-flats, slot, tube ID/OD), with the tool recorded | The 2-5 sizes that must fit to ±0.1-0.2 mm. No phone capture reaches this. | Yes. Calipers that act as a keyboard type straight into the field. | S | **Must have.** This decides whether a part fits first time. |
| 2 | **What it mates with**: screw or insert type, fit class, OEM part number, left or right hand, material and environment | Turns holes into finished counterbores, inserts and pilots. Sets clearance, material and minimum wall. | Yes (form fields) | S | **Must have** |
| 3 | **Printer fit profile** from a test coupon, plus XY/Z shrink per material | Holes printing 0.1-0.3 mm small. ASA/ABS shrinks 0.5-0.8%, which is 4-7 mm on the 900 mm step pad. | Yes | S-M | **Must have** |
| 4 | **The mating face in the reference plane** (a photo-guide rule) | Removes the 3-11% plane error on the face that matters, with no new code | Yes | S (text) | **Do now** |
| 5 | **Hidden features**: depth gauge, pitch gauge, and a contour (profile) gauge photographed on the sheet | Blind depths, undercuts, and curved undersides like the step pad. A gauge reads far better than LiDAR's cm-class error. | Yes | S (fields), M (gauge as a section) | **Do** |
| 6 | **A bigger reference**: a printed intake sheet now, a ChArUco mat later | The reference is too small next to the part. 700/40 = 17.5, rated "bad" in `calib.geometry.js:81`. The ±13% error figure is an estimate (**to confirm**). | Yes | S (sheet), M (mat) | **Do.** The sheet first, the mat in Stage 3. |
| 7 | **EXIF focal and lens, gravity (already read), and a provenance log per upload** | Focal source, and knowing which channels keep metadata. The library picker keeps EXIF except GPS (iOS 16.4+); taking the photo through the picker's camera option drops more. Email is mixed (**to confirm** from the log). | Partial | S | **Do** (log it) |
| 8 | **Lens profile per phone**, from 15-20 shots of the mat | The in-app camera always assumes a 68° view (±25%), which costs 2-6% after Square up. How much distortion the main lens has is unmeasured (**to confirm**). | Yes (HTTPS) | M | **Stage 3**, with the mat |
| 9 | **Track settings and a shake score** in the in-app JPEG comment | Choosing the right lens profile, rejecting blurred shots, and guidance for a later ring capture | Yes (HTTPS) | S | **Stage 2** |
| 10 | **Flatbed scan DPI** | Flat parts and posted-in originals at about 0.04 mm/px, with no tilt or height error | No (scanner on the PC) | S | **Do** if parts get posted in |
| 11 | **A second photo on the same mat**, 20° or more apart | Heights per point on stepped parts (about 1-2 mm) | Yes | M | Stage 3 |
| 12 | **A guided ring of 12-24 stills**, carved into a 3D body | Curved outer shapes, and covers grown around a body | Yes (HTTPS) | L | Stage 3 bet, if the log shows covers or freeform parts dominate |
| 13 | **Video** | An easy customer fallback for shape | Partial (compressed, rolling shutter, no per-frame lens data) | M | Fallback only, never for fit sizes |
| 14 | **Scan-app mesh** (Polycam, Scaniverse, Object Capture) | Envelope, underside and placing features | No to capture (native app); yes to upload. Polycam free exports glTF only. | M | Stage 3, as a reference only. Cm-class at best. |
| 15 | **Torch off/on frame pair** | Shadows traced as edges (+11% on the step pad) | Partial: torch control works on recent iOS, but `getSettings().torch` reads false on iOS 18 (**to confirm** on the phone) | M | Optional, Stage 3 |
| 16 | Portrait HEIC depth, WebXR depth, LiDAR from a web page, AVCameraCalibrationData, monocular depth ML | n/a | No, or cm-class | n/a | **Skip** |

**Honest limit:** no extra phone data makes a 6 mm bore fit. Photos give the shape. Calipers, standard feature sizes and the fit profile make it fit. Multiple photos and video mostly help curved or covered parts, and only once a mat gives each photo its pose.

**Prerequisite:** HTTPS through `tailscale serve`. On plain http, iOS blocks the in-app camera, motion permission and MediaRecorder.

---

## 3. The staged plan

### Stage 1: build first (days each, about 2-3 weeks in all)

**1.1 Job log with outcomes (the gate)** (S)
- **What:** a stable `job_id` on every CalibLog event. A "Job done" tap logs the Fusion minutes and checkboxes for what you still had to add (holes, bosses, fillets, fit, orientation, split, reshape, other). After delivery, a "fit outcome" can be added per interface (fits / tight / loose / reprinted), plus the number of email rounds. `tools/job_report.py` prints medians per job type.
- **Where:** `assets/calib.log.js`, `assets/calib.part3d.js` (status about line 1052), `event_log.py`, new `tools/job_report.py`
- **Gain:** a baseline. Targets: median hands-on time under 30 min, first fit above 80%.
- **Verify:** after 3 jobs, the diagnostics download shows the `job_done` and `fit_outcome` rows.

**1.2 Truth report and a regression set of real jobs** (S)
- **What:** `tools/truth_report.py` groups Real size errors by scale source, focal source, Square up yes/no, height set, job type and capture channel. The step pad and dish rack (photos, recipe, measured truth) become e2e tests that must rebuild to the same volume and pinned sizes.
- **Where:** new tools script; `assets/calib.check.js` (tags); `tests/test_*_e2e.py`
- **Gain:** a measured error budget, and protection against regressions while geometry and STEP change. There are 0 truth events in `logs/` today.
- **Verify:** 20 or more truth rows grouped by method. The e2e tests pass.

**1.3 HTTPS and privacy basics** (S)
- **What:**
  - Document `tailscale serve`. The Phone check shows the exact command when the page is on http.
  - Strip GPS and personal EXIF from saved copies; keep focal, lens and gravity.
  - Keep the brief's contact details and photos out of the diagnostics download unless asked.
  - Filter `server_events` to the job.
  - Add a retention note for `submissions/`.
  - Add auth before any customer-facing exposure.
- **Where:** `README.txt`, `docs/DEVELOPER.md`, `assets/calib.check.js:168`, `app.py:566-642` and the `/api/submit` handler, `assets/calib.log.js:132-136`
- **Gain:** the camera and motion features work on the iPhone, and logs you send to others carry no customer data.
- **Verify:** the https URL opens the in-app camera. A downloaded log has no email, phone or photos unless chosen.

**1.4 Circles stay circles** (S)
- **What:** send circles as `{shape:'circle',cx,cy,r}` instead of a 48-gon. `part_builder._view_holes` and `_cut_view_holes` cut them with `Manifold.cylinder`, with the segment count set by a 0.02 mm chord limit. Old ring holes are still accepted. `View.place()` scales r only under a uniform scale; otherwise it falls back to a ring.
- **Where:** `assets/calibrationOverlay.js:1251-1259`, `part_builder.py:770-789`, `solid_export.build_extrusion`, `calib.part3d.js` viewSpec (about line 335)
- **Gain:** true round holes. This is the enabler for 1.6 and 2.1.
- **Verify:** a unit test slices the built solid and fits the hole radius.

**1.5 Pinned caliper sizes** (S)
- **What:** typed sizes carry a source (calipers / tape / photo). Overall L/W/H feed `known_mm`. A typed hole diameter replaces the traced ring with an exact circle at the traced centre. Warn when a pin disagrees with the photo by more than 8%. The status line and spec show each pinned value and its source.
- **Where:** `part_builder._known` (about line 876), `_view_holes`, `app.export_part` `_spec`, `calib.part3d.js` `body()` (about line 414)
- **Gain:** critical sizes to caliper accuracy (about 0.05 mm) instead of 0.3-1 mm from photos. Estimate: 5-15 min less Fusion per traced job.
- **Verify:** a unit test where a 5.3 mm ring pinned to 5.0 exports 5.0 mm plus compensation. On a real job, the printed hole logged with Real size.

**1.6 Printer fit profile, coupon and shrink** (M)
- **What:** `POST /api/fit/coupon` returns a coupon STL: holes and pegs in 0.05-0.1 mm steps, a slot gauge and an insert pair, labelled by notches. You enter which fit slips, snugs and presses. `data/fit_profiles.json` is stored on the server per printer and material and holds:
  - hole compensation, vertical and horizontal;
  - slip, snug and press clearances;
  - XY and Z shrink;
  - bed size (moved off localStorage).

  Every hole and cavity gets a fit class, replacing the global 0.4 mm clearance.
- **Where:** new `fit_profile.py`, a route in `app.py`, `part_builder` cavity block and `_cut_view_holes`, `solid_export`, `calib.part3d.js:424/774/853` (clearance) and `930-935` (bed)
- **Gain:** bore error drops from 0.1-0.3 mm to about 0.05 mm, and large parts get shrink compensation. Fewer reprints.
- **Verify:** print the coupon and set the profile. On the next 3 jobs, log the designed vs measured bore (new `truth_fit` event).

**1.7 Typed holes from a size table** (M)
- **What:** new `holes_table.py` (editable JSON). Metric and imperial clearance sizes, countersink and counterbore heads, heat-set insert holes, hex nut traps and pilot sizes. Each hole row gets a type, a size suggested by snapping the measured diameter (with its ± shown), a start face with a flip toggle, and a depth. The cutter is a union of cylinders and cones, cut blind or through.
- **Where:** `holes_table.py`, `part_builder._cut_view_holes`, `app.export_part` `_spec`, `calib.part3d.js` hole rows, `solid_export.build_extrusion`
- **Gain:** removes the Fusion hole step. Estimate: 5-15 min per bracket or cover job.
- **Verify:** a unit test per hole type (slice depth and diameter). Print an L-bracket and fit real M4 screws and inserts. `job_done` stops ticking "holes".

**1.8 Bosses in the multi-view hollow** (S)
- **What:** in `_hollow`, union a boss round each hole before the shell is cut (OD = hole or insert D + 2 × max(wall, 1.6 mm), clipped to the outer solid). Insert holes always get a boss. Then run the existing thin-rim check.
- **Where:** `part_builder.py:343`; reuse the logic in `solid_export._cavity` (`481-583`)
- **Gain:** screws on shaped covers no longer cut into thin wall. Estimate: 5-10 min per cover.
- **Verify:** a unit test shows a cross-section with solid material round each hole. Check the slicer preview on the next cover.

**1.9 Rounded corners and a bed chamfer** (S)
- **What:** per view, "round outside r" and "fillet inside r". These are opening and closing offsets on each view's outline before it is extruded; holes are cut afterwards. Refuse if the area changes by more than 8%. A 0.4-0.6 mm chamfer on the bed side and lead-in cones on snug or press holes, applied to STL and 3MF only, so STEP stays sharp.
- **Where:** the `part_builder` cross-section and prism calls, after the orientation turn; `solid_export.build_extrusion` and `build_shell`
- **Gain:** removes most edge-break steps on 2.5D parts. Elephant's foot no longer spoils fits. Estimate: 3-8 min per job.
- **Verify:** a unit test where the area lost equals r²(4−π) on a square. Caliper the first layer against mid-height on a print.

**1.10 STEP for the Extrude path** (S)
- **What:** `/api/export/stl` reuses the STEP and OBJ writers that `export_part` already has. Add the download buttons.
- **Where:** `app.py:948-1080` (reuse from `1240` and `1280`), `assets/calibrationOverlay.js:3331-3336`
- **Gain:** Fusion touch-up starts from a solid, not an STL.
- **Verify:** `smoke_test.py` parses the STEP from this path.

**1.11 Test-fit slice and a 1:1 paper template** (S)
- **What:** one click cuts a 3-5 mm slab through a chosen interface (a bore, clip or lid corner) with `split_by_plane`. Also export the outline and holes as a true-scale PDF/SVG with a 100 mm check bar, to lay on the original. Emboss the job number on a hidden face (option).
- **Where:** `part_builder` (after the build), `app.export_part`, the existing 2D export
- **Gain:** catches scale and trace errors (the +7-11% cases) and tight fits before a full print.
- **Verify:** log the slice's print time and fit outcome, and the template's check bar against a ruler.

**1.12 Square up and the height correction together** (S)
- **What:** return K, R and the ruler scale from `square_up` and compose them with `homography_at_height`. Remove the early return.
- **Where:** `square_up.py:90-234`, `app.py` `/api/square_up` and `/api/plane`, `calibrationOverlay.js:2797-2803`
- **Gain:** removes the remaining 2-11% on tilted photos of thick parts. Until Stage 3's lens profile, it still carries the focal error.
- **Verify:** a synthetic render at 25° tilt with a face 30 mm up gives under 1% error. A real step on the test block checked with Real size.

**1.13 Intake kit** (M)
- **What:** a job-type picker (8-12 types, with "Other" falling back to today's list) that drives the shot list. A key-size form per type with picture hints and the tool used. An "unseen features" checklist (depths, undercuts, wall, thread pitch) that needs a value or "not needed". The rule "put the mating face flat on the sheet". A printable A4/Letter intake sheet: a large known rectangle for the Paper detection, two 40 mm markers and a 100 mm check bar. An attestation, a safety refusal (gas or heat controls, brakes, child seats, load-bearing automotive) and no logos. Deep link with `?type=knob`.
- **Where:** `assets/calib.job.js` (RECOMMENDED; brief at lines 58, 555, 725 and 976), `assets/calib.guided.js`, new `assets/calib.jobtypes.js`, `tools/make_marker.py`, `markers/`, `detect_paper.py` presets, `app.py` submission email and save
- **Gain:** removes one photo round trip on many jobs (estimate 1-3 days of calendar time). Interface sizes arrive measured with calipers.
- **Verify:** count the second requests for photos or sizes over the next 10 jobs against the last 10. The sheet against the 40 mm marker in `truth_report`.

### Stage 2: weeks (order by `job_report` after about 10 jobs)

**Geometry that Fusion treats as features**

**2.1 STEP with true hole and cone faces** (L)
- **What:** tag each cutter (`as_original`) and keep a sidecar with its axis, centre, r and angle. `write_step` groups the tagged triangles into CYLINDRICAL_SURFACE and CONICAL_SURFACE faces with circle edges. Any group that fails a closed-shell check falls back to flat faces.
- **Where:** `cad_export.py:48, 208-290`; the cutters in `part_builder` and `solid_export`
- **Gain:** Fusion measures and edits holes. "Make the holes 0.5 mm bigger" takes seconds.
- **Verify:** import into Fusion: the result is a solid body and Measure reads the diameter. Optional FreeCAD/OCP check in CI.

**2.2 Print orientation, overhang map and teardrops** (M)
- **What:** score the 6 resting faces plus "largest flat face down" by overhang, bed contact, height, vertical holes and a load hint per job type. Show the reason, let the owner step through the alternatives, colour overhangs red, and offer teardrop side holes.
- **Where:** `part_builder._orientation` (`392-413`), `solid_export._print_orientation` (about line 835), `calib.part3d.js` `draw3d`
- **Gain:** solid parts stop downloading "as traced". Estimate: 3-10 min per job and fewer supports.
- **Verify:** a known L-bracket rests on its long leg. Compare the slicer's support estimate on 3 jobs.

**2.3 Finishing operations** (L)
- **What:**
  - blind pockets from traced outlines, offset by the fit class (organisers, shadow boards);
  - floor thickness separate from wall;
  - a rim lip or a matching lid;
  - ribs;
  - finger notches.
- **Where:** a new `_apply_features` after `_cut_view_holes`; `_hollow`; `calib.job.js` `part()` schema
- **Gain:** organiser jobs become photo to print. Estimate: 10-30 min per such job.
- **Verify:** volume-change unit tests. Real tray: the tools drop in.

**2.4 Split for the bed with dowels or a lap joint** (M)
- **What:** cut at the existing bedLine suggestion with `split_by_plane`. Add dowel holes sized from the snug fit, or fall back to a lap joint and warn. Refuse cuts through holes. Export a zip with one body per piece.
- **Where:** `part_builder` (after the build), `calib.part3d.js:928-961`, `app.export_part`
- **Gain:** about 15-30 min per large job.
- **Verify:** caliper the step and gap on a printed test joint.

**2.5 Recipe, revisions and dimension-driven edits** (M)
- **What:** `part.recipe.json` rebuilds the part without re-tracing, as versioned revisions (v1, v2, and a diff). Tap an edge to type its length or angle; set two edges parallel or equal. Hole positions can be typed. "Save this job as a template" with chosen exposed parameters.
- **Where:** `app.export_part`, `calib.job.js`, `calib.part3d.js`, `outline_cleanup`
- **Gain:** "2 mm longer" or "move the hole" takes minutes. Repeat shapes become reusable.
- **Verify:** rebuild 3 past jobs from their recipe to the same volume.

**Parts that should not be traced**

**2.6 Revolve from a half-profile** (M)
- **What:** one square-on side photo, with the ruler in the axis plane. The axis comes from symmetry (`symmetrize_outline`). Correct for the small perspective growth of a round body's outline; see correction 13. An optional End photo checks it is round. Bores (round, D, double-D, hex), a set-screw hole, flutes and a pointer rib are features sized from calipers plus the fit class.
- **Where:** new `revolve_builder.py` (or `part_builder.build_revolved`), `app.py` route, `calib.part3d.js` mode
- **Gain:** a knob or cap drops from about 30-60 min in Fusion to under 10 min in CamScan.
- **Verify:** rebuild a knob you own and test the shaft fit; log OD and bore.

**2.7 Templates, chosen by the job log** (M-L)
- **What:** tube end cap or plug, stepped adapter (shop-vac and PVC presets), spacer, L-bracket with a hole pattern, drawer pull at standard centres. They share field names with the intake form, so a filled brief opens a ready preview. Cap the library at about 5 templates.
- **Where:** new `part_templates.py`, `app.py` `/api/template/<name>`, new `assets/calib.templates.js`, `tests/unit_templates.py`
- **Gain:** about 2-5 min per job, with no Fusion, for the types covered.
- **Verify:** unit tests that bounds and bore match the inputs to 0.01 mm. Print the next 3 template jobs; Fusion minutes = 0.

**Fit and measurement**

**2.8 Snap to nominal, metric and imperial** (M)
- **What:** snap hole diameters to standard sizes, hole patterns to standard spacings (VESA, 2020 extrusion, drawer-pull centres) and dimensions to 0.5 mm or fractional inches. Snap only inside the measured ±, and show every snap as a chip that can be reviewed or undone. A "worn" flag strengthens snapping on worn gears, clips and holes. Pinned spacings move the hole centres by least squares.
- **Where:** new `nominal.py`, `outline_cleanup.straighten_outline`, `calib.geometry.js` `lengthUncertainty`, `calib.units.js`
- **Gain:** removes 0.2-1 mm of photo noise on standard features.
- **Verify:** Real size of snapped holes vs the true holes on 3 jobs.

**2.9 Honest ± and an automatic "please measure these" request** (M)
- **What:** fill `lengthUncertainty`'s `extraRel` with the focal source, a missing height, gravity error and weak edges. Then list each interface whose 2σ is above the chosen fit tolerance and draft the customer email ("caliper A, B, C") with an annotated image.
- **Where:** `assets/calib.geometry.js:129-144`, `calibrationOverlay.js` (`lengthPm` about line 1152), `calib.job.js`
- **Gain:** asks only for the sizes that matter; fewer guessing rounds.
- **Verify:** about 95% of truth errors fall inside the shown 2σ in `truth_report`.

**2.10 Mating body and interference check** (M)
- **What:** a second body in the job (shaft, opening, tube, screw pattern, or a contour-gauge section) from template fields or a trace. Build the part against its negative plus the fit class. Report the minimum gap per interface on the spec sheet.
- **Where:** `part_builder`, `calib.part3d.js`, spec sheet
- **Gain:** fits become modelled, not guessed. Contour-gauge sections cover the step-pad underside.
- **Verify:** the printed fit outcome per interface in `job_report`.

**2.11 More from today's reference and scans** (S-M)
- **What:**
  - Use all 20 marker corners and several markers per photo, solved together. The inner pad corners are currently visualization-only and rounded on a downscaled crop, so they need sub-pixel refinement first.
  - A flatbed DPI scale source (25.4/DPI) with a one-time ruler check.
- **Where:** `calibration_core.py:198-264, 615-655`, `edge_finder.py`, `photo_info.py`, `tests/synthetic_camera.py`
- **Gain:** span error on long parts drops by interpolating between markers (estimate). Flat parts to about 0.05-0.1 mm.
- **Verify:** a synthetic render at 13× span with 3 markers gives under 1%. Scan a steel ruler.

**2.12 Repair from the intact half** (S-M)
- **What:** complete a broken part by mirroring its intact half or the opposite-hand part, and align fragments photographed separately.
- **Where:** the existing mirror and symmetric flows in `outline_cleanup` and `calib.part3d.js`
- **Gain:** stops copying the damage.
- **Verify:** rebuild a broken part and log fit.

**Business loop**

**2.13 Spec sheet, quote, 3MF and job board** (M)
- **What:**
  - an approval sheet: views, pinned sizes with their source, fit classes, material, orientation, disclaimer;
  - a 3MF in the chosen orientation;
  - a quote as a range from volume, then the PrusaSlicer/OrcaSlicer CLI headless with your profiles;
  - a light job board (received, awaiting info, quoted, printing, shipped) and search over past parts;
  - a part requested twice becomes a catalogue item, after an IP check.
- **Where:** new `spec_sheet.py` and `quote.py`, `app.export_part`, the `submissions/` layout, SMTP reused from `_send_submission_email`
- **Gain:** quoting drops from 5-10 min to under 1 min. Repeat parts take no modelling.
- **Verify:** quoted vs slicer time and grams over 5 jobs.

**2.14 Arrival triage and capture metadata** (M)
- **What:** run in the background on `/api/submit`. Check per photo: reference found, span ratio, EXIF and gravity present, size of 1280 px or less (an emailed copy). Put a verdict in the email subject. In-app shots add track settings, orientation alpha and a shake score to the JPEG comment. An `intake` event is logged per upload.
- **Where:** `app.py` (about line 2063), `photo_info.py` (`_camscan_comment`, `_warnings`), `calib.capture.js:339-341`, `event_log.py`
- **Gain:** triage at a glance, and facts on which channels strip metadata.
- **Verify:** replay saved submissions through `tools/triage_replay.py` against your judgement on 20 jobs.

### Stage 3: bigger bets (only where the log points)

**3.1 Mesh import as a reference body** (M-L)
- **What:** import GLB/glTF, OBJ, STL and PLY (glTF is the Polycam free tier). Scale from a typed size or mat corners. Section at chosen planes to feed Trace and Build; place features with fitted cylinders and planes; show a deviation heatmap of the built part against the scan. Never export the scan itself. Later: a cover grown over the body with `level_set` or `minkowski`.
- **Where:** new `mesh_import.py` (trimesh), `part_builder` cavity block, `calib.part3d.js`
- **Gain:** curved substrates become a build instead of remodelling. The scan is cm-class, so use generous clearance and calipers for fits.
- **Verify:** rebuild a short section of the step-pad cover and test-fit it on the truck.

**3.2 ChArUco mat and lens profile per phone** (M)
- **What:** `tools/make_mat.py` writes A4, A3 or tiled mats with a check bar. `mat_detect.py` uses `cv2.aruco.CharucoDetector` (OpenCV 5.1 is installed) for a least-squares homography and the full pose. A Lens check of 15-20 mat shots runs `calibrateCameraCharuco`, keyed by make, model, lens, source and resolution. Undistort points, not images.
- **Where:** new modules, `calibration_core.calibrate_image`, `camera_geometry.py:58, 148-178`, `square_up.py`, `calib.check.js`
- **Gain:** scale error across the mat about 0.2-0.5% (estimate). The focal-length term drops from ±25% to well under 1%.
- **Verify:** reprojection error under 0.5 px. `truth_report` grouped by focal source.

**3.3 Pose-based heights and Side/End views** (M)
- **What:** heights from the mat pose plus one typed part height. Triangulate tapped points across two photos. Side/End views get a pose-based scale. The fit in `info['fits']` is already shown; this measures the view disagreement instead of rescaling it away.
- **Where:** new `triangulate.py`, `camera_geometry`, `part_builder.View` and the fit block (around line 60, 1088-1100, 1183-1237)
- **Gain:** removes the 3-11% plane error and the 5-20% Side/End depth error (estimates).
- **Verify:** test-block step heights within 1.5 mm of calipers.

**3.4 Guided ring capture and carving, video as a fallback** (L-XL)
- **What:** a "Scan around" mode on the mat with an auto-shutter per sector. `carve.py` builds a voxel visual hull and gives Top/Side/End views from it, or a cover over the body. Video frames are picked by sharpness and pose spread.
- **Where:** `calib.capture.js`, `calib.batch.js`, new `carve.py` and `frames.py`
- **Gain:** about 0.5-1 mm on outer shapes from stills; about 1-2 mm from video. Concavities stay missing.
- **Verify:** carve the test block and a knob; `truth_part` with source "carved".

**3.5 Gear generator and snap tabs** (M each)
- **What:**
  - Gears: tooth count plus caliper OD gives module = OD/(z+2), snapped to a standard module or DP, with profile shift and backlash from the fit profile.
  - Snap tabs: a cantilever sized by the material's allowed strain, with a root fillet and an orientation preference.
- **Where:** new `gear_builder.py` and `snap_fit.py`
- **Gain:** jobs you would turn down or spend an hour on.
- **Verify:** mesh against the mating gear; flex a printed tab 20 times.

**3.6 Fusion script export** (L)
- **What:** user parameters, sketches from outlines, extrudes, Fusion HoleFeatures, fillet, shell. Only if you run Fusion scripts.
- **Where:** new `fusion_export.py`
- **Gain:** an editable timeline for the jobs that still need Fusion.
- **Verify:** 3 jobs rebuild in your Fusion, and changing `wall` updates the body.

**3.7 Email-to-job inbox** (M)
- **What:** IMAP intake behind auth. Credentials in env vars only. No auto-replies to unknown senders.
- **Where:** new `mail_intake.py`
- **Gain:** 5-10 min per emailed job.
- **Verify:** forward 5 old emails and check the jobs and verdicts.

**3.8 Multi-body jobs, optional B-rep kernel, torch pair** (M / XL / M)
- **What:** hinge pairs and box plus lid with shared fit classes. build123d for picked-edge fillets, behind a flag. The torch off/on pair only after a device test.
- **Verify:** fillet success rate logged across past recipes.

---

## 4. Not worth doing (and why)

- **A 3D editor in the browser** (push/pull, sketch on a face): it rebuilds Fusion badly. Typed features, dimension edits and the recipe cover it.
- **Replacing manifold3d with a B-rep kernel as the main engine:** OCC fillets fail often on visual hulls, and the dependency is heavy. Tagged-cutter STEP gets true holes for free.
- **Modelled threads under about M8, and gear or spline teeth traced from photos:** never accurate enough. Use inserts, pilots and generators.
- **WebXR, LiDAR or TrueDepth from Safari, Portrait HEIC depth through the picker, AVCameraCalibrationData:** not available on iPhone web, or cm-class.
- **Apple Depth Pro (any version) for focal length:** its licence is non-commercial research only. If a fallback is ever needed, check GeoCalib or Perspective Fields licences first.
- **Learned multi-view or depth models as the main pipeline:**
  - DUSt3R and MASt3R are CC BY-NC-SA, so not for paid work.
  - MapAnything's default checkpoint is CC BY-NC; only the `-apache` weights are usable.
  - Most DA3 and Depth Anything V2 large checkpoints are CC BY-NC.
  - VGGT-1B-Commercial exists but needs a GPU and gives no mm guarantee.
  - Hints only, if ever.
- **Photogrammetry before features and templates exist:** slow, heavy, and it fails on black plastic. Revisit only if "reshape" dominates `job_report`.
- **Video as the primary capture:** compression, rolling shutter, no per-frame lens data.
- **Auto-detecting hole type from photos:** one tap in a dropdown beats fragile detection.
- **FEA, and a fully automatic customer price:** a beam-strain check is enough. Design effort varies too much, so the owner confirms every price.
- **GPS or compass heading:** no geometric value, and a privacy cost.

---

## 5. Questions for the owner (the answers change the plan)

1. Over your last 10-20 jobs, what was the split by type (knobs and caps, adapters, clips, brackets, covers, organisers, gears), and where did the Fusion time go (reshape, holes and bosses, fillets, fit, orientation, split)? *This decides templates vs features vs capture.*
2. Do customers mostly email photos, or use the CamScan page? Do they own calipers, and would they post the part in? *This decides intake page vs inbox, and whether the flatbed path matters.*
3. Which printers, nozzles and materials do you run? Which fasteners and inserts do you stock, and are they metric, imperial, or both? *This decides the fit profiles and size tables.*
4. Do customers receive the STEP or only the printed part? Can you run Python scripts in Fusion? *This decides analytic STEP vs the Fusion-script export.*
5. Will CamScan stay on your tailnet, or face customers publicly? Does the PC have an NVIDIA GPU, or do you have an Apple-silicon Mac? *This decides the auth work and whether Stage 3 reconstruction is realistic.*

---

## 6. Corrections applied

- **FIT_TOLERANCE is not "silent"** (Plan B). Fits are logged in `info['fits']` and shown on the status line (`calib.part3d.js:1058`), and above 8% the build is refused. Kept the real point: the fit absorbs perspective error instead of modelling it.
- **The 0.4 mm clearance default** is at `calib.part3d.js:424/774/853`, not line 186. Bed size in localStorage is at `930-935`.
- **The 48-gon loop** is at `calibrationOverlay.js:1259` (comment at 1251). The chord figures hold: 0.0064 mm for a 48-gon at r = 3 mm, 0.0016 mm at 96 segments.
- **The 16 pad corners** are found for visualization only, on a downscaled crop with rounded positions. They need sub-pixel refinement before they go into a homography.
- **Depth Pro** is non-commercial; the item was dropped. **MapAnything** is Apache only in its `-apache` weights. **DA3 and Depth Anything V2** are allowed only in the named Apache checkpoints. **DUSt3R and MASt3R** are non-commercial. **VGGT** has a commercial checkpoint. **SAM 2** is Apache; **SAM 3** uses a custom licence.
- **The iOS picker** keeps EXIF other than GPS for library photos (iOS 16.4+); the camera option inside the picker strips more. Depth maps don't survive. Email EXIF: **to confirm** from the intake log.
- **The torch pair** was marked "no" on iPhone web by Plan B. Changed to partial, **to confirm** on the device (`getSettings().torch` reads false on iOS 18).
- **"Main lens uncorrected, 0.5-1% edge error"** is **to confirm** with the Lens check.
- **The ±13% figure** for the 40 mm marker on large parts is an estimate (**to confirm**). The thresholds behind it (warn at 5×, bad at 12×) are real.
- **LiDAR ±1 cm** is a best case; larger scans differed by 5-8 cm RMS. Mesh import must accept GLB/glTF (Polycam free tier); Plan A's import listed only OBJ, PLY and STL.
- **Extrude STEP:** reuse `export_part`'s existing STEP and OBJ writers (`app.py:1240`, `1280`) rather than new code.
- **Plan C's arrival triage** was rated S; it is M, because marker detection must run in the background on full-resolution photos.
- **Revolve perspective:** with the reference in the axis plane, a round body's outline reads about r²/(2d²) too large (about 0.5% for a 60 mm knob at 300 mm), not the critic's "about r/d". **To confirm** with a test print.