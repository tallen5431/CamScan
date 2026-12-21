"""The customer photo guide served at GET /guide (app.py).

One self-contained page — inline CSS and SVG sketches, no outside files — that the owner can
link in a reply to a customer's email, or print and send. It asks for the photos and sizes a
custom part needs to fit first time: a ruler flat ON the mounting face, straight-on shots, a
close-up of each mounting hole, a pencil rubbing of a hole pattern on a car body or bracket,
the 2-4 sizes worth measuring, and the original photos (not the squeezed copies email and
messages send). The printable marker sheets in markers/ are offered as an optional extra.

Plain words for someone who has never heard of the app: it is never named here.
"""

_RULER_TICKS = "".join(
    f'<line x1="{x}" y1="0" x2="{x}" y2="{6 if i % 5 else 10}"/>' for i, x in enumerate(range(0, 121, 6)))

GUIDE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>How to photograph your part</title>
<style>
:root { --ink: #1b2328; --soft: #4d5b63; --line: #c9d3d8; --accent: #0a7ea4; --good: #1e7b45; --bad: #b3261e; --tint: #eef6f9; }
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: #fff; color: var(--ink); font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 760px; margin: 0 auto; padding: 20px 16px 40px; }
h1 { font-size: 1.6rem; line-height: 1.25; margin: 0 0 6px; }
.lead { color: var(--soft); margin: 0 0 18px; }
section { border-top: 1px solid var(--line); padding: 16px 0 10px; break-inside: avoid; page-break-inside: avoid; }
h2 { font-size: 1.15rem; margin: 0 0 8px; display: flex; gap: 10px; align-items: baseline; }
h2 .n { flex: 0 0 auto; display: inline-flex; width: 1.7em; height: 1.7em; border-radius: 50%; background: var(--accent);
        color: #fff; align-items: center; justify-content: center; font-size: .9rem; }
p, li { margin: 0 0 6px; }
ul { padding-left: 1.2em; margin: 0 0 8px; }
.row { display: flex; flex-wrap: wrap; gap: 12px; margin: 8px 0 4px; }
figure { margin: 0; flex: 1 1 210px; background: var(--tint); border-radius: 10px; padding: 8px; text-align: center; }
figure svg { width: 100%; height: auto; max-height: 170px; }
figcaption { font-size: .85rem; color: var(--soft); }
.ok { color: var(--good); font-weight: 700; }
.no { color: var(--bad); font-weight: 700; }
.box { background: var(--tint); border-left: 4px solid var(--accent); border-radius: 6px; padding: 10px 12px; margin: 8px 0; }
a { color: var(--accent); }
/* 44 px rows: these are tapped on a phone, and a bare text link was 24 px tall */
.links a { display: inline-flex; align-items: center; min-height: 44px; padding: 0 12px; margin: 2px 8px 2px 0;
           border: 1px solid var(--line); border-radius: 8px; text-decoration: none; }
.foot { color: var(--soft); font-size: .85rem; margin-top: 18px; }
.print { margin: 0 0 14px; }
.print button { font: inherit; padding: 8px 14px; border-radius: 8px; border: 1px solid var(--line); background: #fff; cursor: pointer; }
svg .part { fill: #d9e2e6; stroke: #4d5b63; stroke-width: 2; }
svg .ruler { fill: #f6d77a; stroke: #8a6d17; stroke-width: 1.5; }
svg .ticks line { stroke: #6b5512; stroke-width: 1; }
svg .hole { fill: #fff; stroke: #4d5b63; stroke-width: 2; }
svg .paper { fill: #fff; stroke: #8796a0; stroke-width: 1.5; }
svg .rub { fill: #8f9aa1; }
svg .tape { fill: #e8dcc0; opacity: .9; }
svg .phone { fill: #2b3439; }
svg .dim { stroke: var(--accent); stroke-width: 2; fill: none; }
svg .goodl { stroke: var(--good); stroke-width: 3; fill: none; }
svg .badl { stroke: var(--bad); stroke-width: 3; fill: none; }
svg text { font: 12px system-ui, sans-serif; fill: #1b2328; }
@media print {
  body { font-size: 11pt; }
  main { max-width: none; padding: 0; }
  .print { display: none; }
  section { padding: 8px 0 4px; }
  figure { background: none; border: 1px solid var(--line); }
  figure svg { max-height: 120px; }
  a { color: var(--ink); text-decoration: none; }
  a[href^="http"]::after { content: " (" attr(href) ")"; font-size: .8em; }
  @page { margin: 14mm; }
}
</style>
</head>
<body>
<main>
<h1>How to photograph your part</h1>
<p class="lead">A few careful photos let us make a part that fits first time. The part's mounting face and its
holes matter most. This takes about 10 minutes.</p>
<div class="print"><button type="button" onclick="window.print()">Print this page</button></div>

<section id="flat">
<h2><span class="n">1</span>Lay a ruler flat on the face you photograph</h2>
<p>Lay a ruler, a tape measure, or a plain A4 or Letter sheet <b>flat against the face you are photographing</b> &mdash;
not beside the part, and not on the table under it. Do this for every photo. If you only do one face well, make it the
<b>mounting face</b> (the side that bolts or clips on).</p>
<p><b>Cover lying open-side down?</b> Its bottom edge is lower than the ruler on top of it &mdash; enter that height
after tracing (the app asks whether the face you traced is higher or lower than the ruler).</p>
<div class="row">
<figure>
<svg viewBox="0 0 220 110" role="img" aria-label="Ruler lying on top of the part">
<rect class="part" x="30" y="50" width="160" height="45" rx="3"/>
<g transform="translate(50,38)"><rect class="ruler" x="0" y="0" width="120" height="12"/><g class="ticks">""" + _RULER_TICKS + """</g></g>
<path class="goodl" d="M188 18 l8 8 l14 -16"/>
</svg>
<figcaption><span class="ok">Yes:</span> the ruler lies on the face in the photo</figcaption>
</figure>
<figure>
<svg viewBox="0 0 220 110" role="img" aria-label="Ruler on the table beside the part">
<rect class="part" x="20" y="30" width="110" height="65" rx="3"/>
<g transform="translate(140,83)"><rect class="ruler" x="0" y="0" width="70" height="12"/></g>
<path class="badl" d="M186 12 l20 20 M206 12 l-20 20"/>
</svg>
<figcaption><span class="no">No:</span> a ruler beside or below the part reads the wrong size</figcaption>
</figure>
</div>
</section>

<section id="straight">
<h2><span class="n">2</span>Hold the phone straight on</h2>
<ul>
<li>Hold the phone <b>parallel to the face</b>, looking straight at it, not at an angle.</li>
<li>Get the <b>whole part in the frame</b>, with a little space round it.</li>
<li>Use <b>good, even light</b> (daylight or a bright room). No harsh shadows across the edges.</li>
<li><b>No zoom</b>, and do not use the 0.5&times; lens &mdash; step back instead, until the whole part fits with a
little space round it (about 1 m for a 90 cm part, 30-50 cm for a small one).</li>
<li><b>One photo per face:</b> top, side and end.</li>
</ul>
<div class="row">
<figure>
<svg viewBox="0 0 220 120" role="img" aria-label="Phone held flat above the part">
<rect class="phone" x="70" y="8" width="80" height="10" rx="3"/>
<path class="dim" d="M110 22 v40" stroke-dasharray="4 4"/>
<rect class="part" x="40" y="70" width="140" height="35" rx="3"/>
<path class="goodl" d="M190 18 l8 8 l14 -16"/>
</svg>
<figcaption><span class="ok">Yes:</span> phone flat over the face, straight on</figcaption>
</figure>
<figure>
<svg viewBox="0 0 220 120" role="img" aria-label="Phone tilted at an angle">
<g transform="rotate(-30 70 30)"><rect class="phone" x="30" y="25" width="80" height="10" rx="3"/></g>
<rect class="part" x="70" y="70" width="140" height="35" rx="3"/>
<path class="badl" d="M186 12 l20 20 M206 12 l-20 20"/>
</svg>
<figcaption><span class="no">No:</span> a tilted phone stretches one end</figcaption>
</figure>
</div>
</section>

<section id="holes">
<h2><span class="n">3</span>A close-up of each mounting hole</h2>
<p>Take one more photo of <b>each mounting hole</b> (or each group of holes), with the ruler laid <b>across the hole</b>,
straight on and in focus.</p>
<div class="row">
<figure>
<svg viewBox="0 0 220 110" role="img" aria-label="Ruler across a hole">
<rect class="part" x="20" y="15" width="180" height="85" rx="4"/>
<circle class="hole" cx="110" cy="57" r="20"/>
<g transform="translate(50,51)"><rect class="ruler" x="0" y="0" width="120" height="12"/><g class="ticks">""" + _RULER_TICKS + """</g></g>
</svg>
<figcaption>The ruler crosses the middle of the hole</figcaption>
</figure>
</div>
</section>

<section id="rubbing">
<h2><span class="n">4</span>Holes on a car body or bracket: make a pencil rubbing</h2>
<p>For a hole pattern you cannot bring in (a steel step, a door panel, a bracket on the car), a rubbing is the most
accurate thing you can send. Paper lies flat, so it records the true hole positions.</p>
<ol>
<li><b>Tape a sheet of paper</b> over the mounting face so it cannot slide.</li>
<li><b>Rub the side of a pencil</b> over the paper. The holes and the edges show up as clean shapes in the grey.
<b>Rub hard so the holes show clearly</b>, and mark each hole's centre with a dot.</li>
<li>Mark which way is up, and which side faces you.</li>
<li><b>Lay a ruler on the sheet</b> (or draw a line along one and write its length, e.g. 100 mm).</li>
<li>Take the sheet off, lay it <b>flat on a table</b> and photograph it straight on &mdash; or scan it.</li>
</ol>
<div class="row">
<figure>
<svg viewBox="0 0 220 120" role="img" aria-label="Paper taped over a bracket, rubbed with a pencil">
<rect class="paper" x="25" y="12" width="170" height="96"/>
<rect class="tape" x="15" y="6" width="34" height="12" transform="rotate(-20 32 12)"/>
<rect class="tape" x="172" y="6" width="34" height="12" transform="rotate(20 189 12)"/>
<rect class="rub" x="40" y="28" width="140" height="50" rx="4"/>
<circle class="hole" cx="68" cy="53" r="9"/>
<circle class="hole" cx="152" cy="53" r="9"/>
<g transform="translate(50,88)"><rect class="ruler" x="0" y="0" width="120" height="12"/><g class="ticks">""" + _RULER_TICKS + """</g></g>
</svg>
<figcaption>Holes show white in the pencil; a ruler on the sheet gives the size</figcaption>
</figure>
</div>
</section>

<section id="measure">
<h2><span class="n">5</span>If you have calipers or a tape, measure these</h2>
<ul>
<li><b>Hole centre to hole centre</b> for each pair of mounting holes (the most useful number of all).</li>
<li><b>Each hole's diameter</b>, and the screw or clip that goes in it, if you know it.</li>
<li>The <b>thickness</b> of the part (or the panel it fits on).</li>
<li>The <b>2-4 sizes that must fit</b> &mdash; for example a bore, a peg, or the gap it clips into.</li>
</ul>
<div class="row">
<figure>
<svg viewBox="0 0 220 100" role="img" aria-label="Centre to centre distance between two holes">
<rect class="part" x="15" y="25" width="190" height="60" rx="4"/>
<circle class="hole" cx="55" cy="55" r="12"/>
<circle class="hole" cx="165" cy="55" r="12"/>
<path class="dim" d="M55 55 H165 M55 47 v16 M165 47 v16"/>
<text x="110" y="18" text-anchor="middle">centre to centre</text>
</svg>
<figcaption>Write each size down with what it is and whether it is mm or inches</figcaption>
</figure>
</div>
</section>

<section id="originals">
<h2><span class="n">6</span>Send the original photos</h2>
<p>Phones and email often shrink photos to save space, and the small copy loses the detail we measure from.</p>
<ul>
<li><b>iPhone Mail:</b> when it asks about the size, choose <b>Actual Size</b>.</li>
<li><b>Messages, WhatsApp and the like:</b> send the photos <b>as a file / document</b>, not as a photo.</li>
<li>Or share a link to the photos (Google Photos, iCloud, Dropbox).</li>
</ul>
</section>

<section id="markers">
<h2><span class="n">7</span>Optional: a printed size card</h2>
<p>If you have a printer, a printed marker card laid flat on the face can set the size for a <b>small part</b>. Print it at
<b>100% / actual size</b> (not "fit to page").</p>
<p class="box"><b>For parts longer than about 30 cm, use a ruler or tape along the part; the card is too small.</b>
A 4 cm card next to a 90 cm part can put every size out by several percent.</p>
<p class="links">
<a href="markers/camscan-wallet-card.svg" target="_blank" rel="noopener">Wallet card</a>
<a href="markers/camscan-marker-40mm.svg" target="_blank" rel="noopener">40 mm marker</a>
<a href="markers/camscan-marker-60mm.svg" target="_blank" rel="noopener">60 mm marker</a>
<a href="markers/camscan-marker-30mm.svg" target="_blank" rel="noopener">30 mm marker</a>
</p>
</section>

<div class="box"><b>Checklist:</b> ruler flat on each face &middot; one straight-on photo per face &middot; a close-up of
each hole &middot; a rubbing for holes on the car &middot; any sizes you measured &middot; original photos.</div>
<p class="foot">Thank you &mdash; reply to the email with the photos and sizes, and we will be in touch.</p>
</main>
</body>
</html>
"""
