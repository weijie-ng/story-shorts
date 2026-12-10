# Grouped takes: the group prompt

Several consecutive shots can be one call when the film's video model record says it can cut within a take (`cuts_in_take`). The rules for when to group and how to write the members are in the camera skill's Grouped takes section. This page holds the form of the group's prompt, which is the same for every such model. What one model's sources say about it, and its numbers, are in that model's own files (for HappyWan: [happywan-prompting.md](happywan-prompting.md) and [happywan-facts.md](happywan-facts.md#grouped-takes)). The steps that measure grouped takes against shots made one by one are in [grouped-takes-test.md](grouped-takes-test.md).

## The group's prompt

When the film's video model can cut within a take, `story-shorts prompts` builds one prompt for a group of shots, in `05_prompts/G01.md`. A field that reads the same in every shot is written once, at the top. A field that differs is written inside each shot's time range. `camera` and `action` are always per shot. A line with no text is left out. The ranges have no gaps and use whole seconds from each `dur`.

```
ONE TAKE:       <seconds> s, <n> shots, with hard cuts at <t1> s and <t2> s and at no other time. Each shot below is a time range.
STYLE:          <shared style>
LIGHTING:       <shared lighting>
LOCATION:       <shared location>
REFERENCES:     <groups.G01.map: one sentence per attached image, in attach order>
SETUP:          <groups.G01.setup>
VOICE / SOUND / ON-SCREEN TEXT: <shared lines>
0-<t1>s:        SHOT & CAMERA: <camera> ACTION: <action, naming each character in the shot> <a field that differs from the shared one>
<t1>-<t2>s:     ...
```

Name each character in each shot. Leave out "one continuous shot" and "no cuts". The group sends frames or references, never both.

## Retaking one shot of a group

- A member with a chain frame retakes alone from the kept take of the shot before it (`story-shorts shot S03 --alone`).
- A member with its own start frame and no chain retakes alone from that frame, as a single shot.
- A member that has no start frame and no chain frame, in a group that sends references, retakes alone with the group's references and its reference map, as the group sent them. That covers the first shot of a reference group.
- A later member of a frame group that has neither a chain frame nor a start frame is refused: set `"chain": true` on it in `shots.json` and run `story-shorts prompts`, or use `--with-refs`.
- `--with-refs` asks for the group's references and map for any member.
- `story-shorts shot S03 --dry-run` prints both costs and says which of these the lone retake would be.
