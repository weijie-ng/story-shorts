# Location: Attic (example)

Derived from `establishing.png`, which is the master view for this location. `02_references/refs.json` reads the three quoted sections below, so edit them here and nowhere else.

## Files
- [x] `establishing.png`: master camera view (camera C1 at the floor hatch, looking at the window)
- [x] `floor-plan.json`: **required** master plan in cm (room, window, furniture, cameras C1, C2, P2, P4, P6)
- [x] `floor-plan.svg`: annotated vector plan for people, built from the JSON
- [x] `floor-plan.png`: same plan without text, built from the JSON, attached to view and frame jobs
- [x] `reverse-angle.png`: camera C2, from the window looking back at the hatch
- [x] `scale-view.png`: establishing angle with Mira standing in it for scale
- [x] `location-sheet.png`: the four views above, assembled into one sheet by the script
- [x] `color-keys.png`: dusk · moonlight · cyan glow

## Locked description
> A small, cozy, dusty wooden attic in an old seaside house, about 3 metres wide and 4 metres deep, with a steep gable roof, exposed rafters, worn wide floorboards and a bare light bulb hanging from the ridge in the middle of the room.

## Layout
> Far gable wall: a round four-pane window about 80 cm across, its bottom edge at Mira's chest height and its top above her head; directly below it a low bookcase as high as Mira's waist, with books, rolled maps and two glass floats on top. On the floor in front of that bookcase, centred under the window: the steamer trunk. Left wall: tall open shelves under the sloping roof holding rolled sea maps, books and glass floats, with more glass floats on the floor below them. Right wall: a single bed with a teal blanket, its head end toward the window and its foot end toward the hatch. Near gable wall: a plain wooden wall with a square floor hatch about 70 cm wide in the floor in front of it, the top of a wooden ladder poking up through the hatch. Middle of the room: open floor under the hanging bulb.

## Sizes
> The steamer trunk is dark brown leather with brass corners, latches and straps, about 90 cm wide and 50 cm tall, nearly twice as wide as it is tall: its top reaches the hem of Mira's shorts when she stands and her waist when she kneels upright. The glass fishing floats in rope nets are small, about 18 cm across: half the height of Mira's head and a third of the trunk's height.

## Cameras on the plan
The plan labels its start-frame cameras P2 to P6, for shots the example only sketches; it ships S01 alone, framed from C1. A new plan labels each camera with its shot id (S02).

| Camera | Used for | Looks toward |
|---|---|---|
| C1 | establishing.png, scale-view.png, S01's frames (a little closer) | round window |
| C2 | reverse-angle.png | floor hatch |
| P2 | start frame: Mira climbs through the hatch | floor hatch |
| P4 | start frame: Mira opens the trunk | trunk, window |
| P6 | start frame: the compass glows | Mira, window behind her |

## Lighting states used
The three states of `color-keys.png`, each read through a variable in `refs.json` (`ATTIC_DUSK`, `ATTIC_NIGHT`, `ATTIC_TO_GLOW`).

### Dusk
> Warm orange dusk light through the round window falls across the trunk and the floor in front of it; the roof slopes and the corners stay in soft brown shadow. Rain taps on the glass and a thin haze of dust hangs in the beam.

### Night
> Night: dim, cool moonlight blue through the round window; the rest of the attic falls into deep blue shadow. The rain has stopped and the air is clear and still.

### To glow
> the compass in the open steamer trunk glows a strong cyan, and its light rises out of the trunk onto the faces and the wood nearest it. The weather outside stays as it was, and the air near the trunk shimmers with a few cyan motes.

## Clay materials
The example was made on the `frames` route, so the attic has no clay yet; this is the paragraph its set would get once layout gives it its colours and greys.

> The mid-grey floor is worn wide floorboards, dark honey brown; the pale grey slopes overhead are the steep gable roof's boards between exposed rafters, warm brown wood; the blue box under the round window is the steamer trunk, dark brown leather with brass corners, latches and straps.

## Used in shots
- S01
