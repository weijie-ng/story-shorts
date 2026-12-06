# Film shapes: vertical, widescreen, 2.39

Note: In a colour film, "grey" in this file means the element's brightness (the luma of its colour), and a gap in grey is a gap in brightness. The colour film's touching and plane gap is 15, where a grey film's is 12.

## Contents
- Choose once, block for it
- Vertical 9:16
- Widescreen 16:9
- 2.39:1 inside 16:9
- What changes between the shapes
- Restack, do not crop
- Quick numbers

## Choose once, block for it

A film has one shape, set at the start. Every shot is blocked in Blender for that shape: the Blender camera, the guides and the clay render all use it. Do not block in one shape and crop to another: the focal subject, the depth and the lines all depend on the shape. If a film must exist in two shapes, treat it as two films and re-block each shot.

## Vertical 9:16

Frame 1080 x 1920 (the numbers below are percentages, so any size works). Platform buttons and text cover the top, the bottom and the right edge. The exact numbers are in the `story-shorts:director` skill's `story-structure.md` (safe zones on a 1080x1920 frame: roughly the bottom 300-350 px, the right 120-160 px and the top 120 px). As percentages that is about the bottom 16-18%, the right 11-15%, and the top 6%. Verify against the platform's overlay before a release.

- **Usable stage:** from about 6% to about 82% of the height, and from the left edge to about 88% of the width. Keep the centre of mass a little above the middle of the frame (around 42-45% from the top).
- **Eyes:** about 25-35% from the top for a medium close shot, so the face sits clear of the top zone.
- **Headroom:** small to moderate. The top zone already takes the top 6%, so do not add more air above the head than the shot needs. A full-length figure uses the height; do not leave a large empty top.
- **Lead room:** the frame is narrow, so side room is scarce. Lead the eye up or down the frame, or into depth (toward or away from the camera), rather than sideways. Keep a small side lead room for a walking or looking figure (about 10-15% of the width) and offset the subject to roughly 40/60.
- **Figures:** one or two at medium size or closer. Three or more work only when stacked in depth (near, mid, far) or in a tight group. A line of five across the width reads as specks.
- **Depth reads by:** height in the frame (farther is higher), overlap, size, and vertical lines (stairs, shafts, trunks, towers, a road running up the frame). Tall settings work. A long horizontal set loses its length.
- **Leading lines:** vertical, or converging toward a point high in the frame. A horizontal line crossing a vertical frame becomes a barrier; use it on purpose (a ledge, a threshold).
- **Frames within frames:** tall ones (doors, gaps between trunks, shafts of light).
- **Hierarchy:** the focal subject should survive a tiny phone view, so give it a large grey gap and a clean ground. Keep important detail out of the zones and out of the outer 4% of the frame.
- **Big against small:** a vertical frame suits a looming mass above or below a small figure. Place the mass in the part of the frame that the platform covers if it has no key detail, and the small figure in the stage.

## Widescreen 16:9

- **Usable area:** the whole frame with about 5% margins. No platform overlay is assumed; keep subtitles and title cards out of the key shapes if the film has them.
- **Eyes:** on the upper third line for a conversational shot.
- **Headroom:** normal. Faces may sit at the upper third.
- **Lead room:** generous. Leave space in the direction of the gaze and the movement; a figure facing the edge feels trapped, which is a tool when you want it.
- **Figures:** two to four in a row read well. Groups can be arranged in a line, a triangle or a diagonal. Crowds are workable.
- **Depth reads by:** lateral layering (left and right overlap), receding diagonals, the horizon and its height, scale across the width.
- **Leading lines:** horizontal and receding diagonals (roads, tables, shorelines, rooflines). Verticals read as bars dividing the frame and are good for separation.
- **Frames within frames:** doors, windows and arches placed off-centre, with the subject inside.
- **Negative space:** a large side area is a strong "loneliness" or "pressure" device.

## 2.39:1 inside 16:9

Omni generates 16:9; the 2.39:1 bars are added in the edit. The bars remove about 12.8% of the frame height at the top and at the bottom: the visible band is the middle 74.4% of the height (since 1.778 / 2.39 = 0.744). In percentages of the full frame, the band runs from about 12.8% to 87.2% from the top.

- **Block for the band.** Set the Blender camera to 16:9 for the clay (Omni needs the full frame), and add guides for the band. Every key shape, the face, the hands and the action sit inside the band with a few percent to spare, so about 16% to 84%. Treat the outer 13% as bars.
- **Extra set above and below is allowed,** but nothing the story needs. Keep it at the ground grey and quiet. High-contrast shapes there are wasted and may pull Omni's attention toward things the edit will cover.
- **Eyes:** on the upper third of the band, about 38% from the top of the full frame.
- **Headroom:** small. The band is short; a close shot loses little air above the head.
- **Lead room:** generous, as in 16:9.
- **Figures:** two-shots and three-shots are the natural size. One figure plus wide space is strong. A standing figure and its face fill the height quickly, so use a medium or wider shot for full-length figures.
- **Depth reads by:** lateral layers and scale; the band leaves little height to stack things, so depth by overlap and size does more of the work.
- **Leading lines:** horizontal and receding diagonals; verticals are short.
- **Why bother:** the narrow band makes horizontal arrangements (two people apart, a long table, a row of trees, a horizon) feel cinematic and calm. Choose it for slow, spatial films; avoid it for stories that need tall settings or many stacked planes.

## What changes between the shapes

| | 9:16 | 16:9 | 2.39 in 16:9 |
|---|---|---|---|
| Stage | 6%-82% height, left to about 88% width | whole frame, 5% margins | 16%-84% height, whole width with margins |
| Eyes (from top) | 25-35% | about 33% | about 38% |
| Headroom | small to moderate | normal | small |
| Lead room | small; lead up, down or into depth | generous | generous |
| Figures | 1-2, more only in depth | 2-4 in a row | 2-3 in a row, or one with space |
| Depth reads by | height, overlap, vertical lines | lateral layers, diagonals, horizon | lateral layers, scale |
| Strong leading line | vertical or converging up | horizontal or receding diagonal | horizontal |
| Strong negative space | above or below the subject | to the side | to the side |
| Frame within frame | tall doors, gaps | doors, windows, arches | wide openings |

## Restack, do not crop

Going from a wide layout to a tall one is a re-blocking job, not a crop (after the `shot-composition` guidance):
- A side-by-side pair becomes a pair in depth (one near, one far) or one above the other (stairs, a ledge, a bank).
- A horizon-led setting becomes a vertical setting: raise the camera or tilt, and use the height.
- A focal subject at a third on the width moves to the centre band so it survives the narrow frame and the right-edge strip.
- Re-do the clay greys: the grey gaps for the planes now stack up the frame rather than across it.

The reverse (tall to wide) also needs re-blocking: the vertical stack becomes lateral layers, and the single central line of action becomes a diagonal.

## Quick numbers

| Shape | Visible area | Key detail stays |
|---|---|---|
| 9:16 | full frame, UI over top about 6%, bottom about 17%, right about 12% | inside about 6%-82% height, and about 4% in from the edges |
| 16:9 | full frame | inside about 5% margins |
| 2.39 in 16:9 | middle 74.4% of height (12.8%-87.2%) | inside about 16%-84% height, and about 4% in from the sides |
