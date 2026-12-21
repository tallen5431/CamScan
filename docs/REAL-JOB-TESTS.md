# Testing CamScan on real parts

These tests tell us how accurate CamScan is on your phone, printer and parts, which
synthetic test images can't. Each one takes 10–30 minutes. Do them roughly in order; the
first three set up everything the later ones rely on.

Before you start:
- Use the https address (`tailscale serve --bg 8059`, then `https://<machine>.<tailnet>.ts.net`).
  The camera, the level and Phone check only work there.
- Have calipers, a steel ruler and a 3–6 mm drill bit or steel pin.
- After each test: ⚙️ Settings → 🧾 Download diagnostics, and keep the file. Every ✓ Real
  size check and Job done goes into it.

## 1. Phone check (5 min)
1. Start page → 📱 Phone check. Follow the level test: flat on the table, turned end for end,
   upright, sideways.
2. Save to diagnostics.

**Tells us:** whether your iPhone's tilt sensor and camera work in CamScan, and the sensor's
offset, which is then subtracted from every tilt reading.

## 2. Printer fit coupon (30 min, mostly printing)
1. ⚙️ Settings → 🎯 Printer fit → download the coupon. Print it in the plastic you use
   most (PETG or ASA) at your normal settings.
2. Push your drill bit or pin into the front row. The first hole it slides into snugly gives
   the hole compensation.
3. Try the loose peg in the back row: note which holes it slides, pushes and presses into.
4. Caliper the bar's length (100 mm nominal) and height (10 mm nominal).
5. Enter results. Leave the first-layer chamfer at 0.4 mm unless your first layer prints
   without any squash. Type the printer and plastic, then Save.

**Tells us:** your printer's real hole and shrink numbers. Everything typed after this uses
them.

## 3. Flat part with known sizes (15 min)
Pick something flat with holes whose sizes you know: a bracket, a hinge plate, a PCB.
1. Photograph it three ways, each with the ruler flat beside it:
   a. square on, from the camera roll;
   b. with 📷 Camera + level (wait for green);
   c. deliberately tilted about 20°, then ✨ Tidy → Square up.
2. For each: set the scale, Trace, then ✓ Real size on the overall length and two holes.

**Pass:** lengths within 0.5 % and holes within 0.3 mm. Note which of a/b/c reads best.

## 4. Print a holed part and check the fit (1 hour incl. printing)
Use the part from test 3.
1. 🧩 Build 3D part (Top + typed height). In 🔩 Holes, give the holes their real types:
   clearance for the screws you'd use, a heat-set insert, and "Pin / peg" set to Snug for
   your drill bit.
2. 📏 Hole spacing: type two caliper distances between hole centres.
3. 📄 Check the holes → 1:1 PDF. Print at 100 % / actual size and measure the 100 mm bar.
   Lay the paper on the real part: do the circles sit on the holes?
4. Print the part. Do the screws pass, the insert go in, the pin fit snugly, and the holes
   line up with the original?
5. ✓ Real size on the 3D view with the printed part's L × W × H. Then ✅ Job done.

**Pass:** fits first time. If not, note which hole and by how much; that tells us whether
the photo, the spacing or the printer fit is off.

## 5. Hole pattern from a rubbing (20 min)
Something with a mounting pattern you can't easily measure, e.g. a panel or the back of a
bracket.
1. Tape paper over the holes and rub the edges with a pencil. Photograph the paper flat with
   the ruler on it.
2. Trace it, use it as Hole pattern on your part's Top view, type one or two spacings.
3. Print the 1:1 PDF and lay it back on the real holes, or print the hole plate.

**Pass:** the template drops over the real holes. This is the check that replaces posting a
test part to the customer.

## 6. Long part, split to fit the bed (2–4 hours incl. printing)
A long shape, e.g. a 600–900 mm board, trim strip or a step-pad-like cover.
1. Top photo with the ruler lying on the part's top face, taken slightly angled. Trace, then
   ⊞ Square up, then "Set height →" and enter minus the part's height (e.g. −45) so the
   bottom edge is measured. Then a square-on Side photo.
2. Build it with a 3 mm wall (the default for a long, flat part). Tap "✂ Too big — split to
   fit". Check where the cuts land: not through holes, pieces a sensible length. Move one
   with − / + to see it update.
3. "⬇ Download pieces (ZIP)", print two neighbouring pieces and their joining tab, and
   glue them as ASSEMBLY.txt says.

**Pass:** the joint lines up and is strong enough, and the overall length is within 1–2 mm
of the real part. Also try ✓ Real size on the 3D view with the real part's L × W × H.

## 7. A real customer job, end to end
Do the next real email job in CamScan first, and only open Fusion for what's still missing.
1. Reply with the /guide link for photos and sizes.
2. When the part is done, ✅ Job done: minutes still spent in Fusion, test parts sent, what
   you still had to add by hand. Later, record whether it fitted.

After about 5–10 jobs, `python tools/job_report.py camscan-diagnostics-*.json` shows where
the time still goes, and that decides what gets built next.

## Send back
- The diagnostics files.
- For each test, a line or two: pass/fail, how far off, what was confusing.
- Photos of failed fits (the printed part against the real one) help, but leave customer
  photos out unless the customer agrees.
