"""The names of a film's folders, in one place.

Every path the code builds and every folder name it prints comes from here, so a folder is renamed in one line.
Each numbered folder has its own number, and the Locations stage is called `locations` in both places it has files.
Paths are strings with `/`, as they are written in the film's JSON files and in messages.
"""

STORY = "01_story"

REFERENCES = "02_references"
LOCATIONS_DIR = "locations"  # the subfolder's name, in 02_references/ and in 03_blender/
CHARACTERS = f"{REFERENCES}/characters"
PROPS = f"{REFERENCES}/props"
STYLE = f"{REFERENCES}/style"
VOICE = f"{REFERENCES}/voice"
LOCATIONS = f"{REFERENCES}/{LOCATIONS_DIR}"

BLENDER = "03_blender"
BLENDER_SHOTS = f"{BLENDER}/shots"
STANDINS = f"{BLENDER}/standins"
BLENDER_LOCATIONS = f"{BLENDER}/{LOCATIONS_DIR}"

FRAMES = "04_frames"
PROMPTS = "05_prompts"
GENERATIONS = "06_generations"
EDIT = "07_edit"
EXPORTS = "08_exports"

QC = "qc"
RAW = "raw"
TOOLS = "tools"
STATE = ".story-shorts"

# Every top-level folder `story-shorts init` creates (the numbered ones, then the rest).
TOP_LEVEL = (STORY, REFERENCES, BLENDER, FRAMES, PROMPTS, GENERATIONS, EDIT, EXPORTS, QC, RAW)
