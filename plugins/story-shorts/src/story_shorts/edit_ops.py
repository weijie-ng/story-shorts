"""What a shot's "edit" in 05_prompts/shots.json may hold: the changes the cut makes to a take."""

# reframe: enlarge; from: use a range of another shot's take; reverse; speed; hold_s: freeze the last frame;
# pingpong_s: play back and forth; drop: cut out ranges; dissolve_s: into this shot from the previous one;
# sfx: added sounds; tone: match the light of a neighbouring shot.
EDIT_KEYS = ("reframe", "from", "reverse", "speed", "hold_s", "pingpong_s", "drop", "dissolve_s", "sfx", "tone")
