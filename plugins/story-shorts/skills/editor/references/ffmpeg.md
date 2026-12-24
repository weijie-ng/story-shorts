# ffmpeg recipes for the editor

Run every command from the film folder, with paths relative to it. Each recipe was run with ffmpeg on a 24 fps 9:16 file with stereo AAC sound. None names a frame size, so they work as they are on 16:9 and at 720p. Replace the times, levels and file names with your own. The quoting works in bash and in PowerShell.

`story-shorts cut` and `story-shorts export` do the cutting, a take's free edits (`edit` in `shots.json`, cross-dissolves and sound effects included), the narration mix, the captions of narration lines, the music bed and the letterbox. These recipes are for looking at files, for shaping a sound before the cut lays it, and for the hand steps after the export (stage 13 of the editor skill), in this order: `DLG` or `TEXT` captions, then dissolves and dips. Each writes a new file named after the export it came from.

## Contents

- Look before you change anything
- Exact colour
- Sound effects, bridges and pre-laps
- Captions for `DLG` or `TEXT` lines
- Dissolve or dip
- Check the final file
- Pitfalls

## Look before you change anything

Size, frame rate and duration:

```
ffprobe -v error -show_entries stream=codec_type,width,height,r_frame_rate:format=duration -of compact 08_exports/my-film_v1.mp4
```

Levels. In the summary, `I:` is the loudness (export aims at −14 LUFS) and `Peak:` the true peak (keep it at or under −1 dBFS). `volumedetect` reads only the sample peak, which can be several dB under the true one:

```
ffmpeg -hide_banner -nostats -i 08_exports/my-film_v1.mp4 -vn -af ebur128=peak=true:framelog=verbose -f null -
```

One still at a time:

```
ffmpeg -v error -y -ss 12.50 -i 08_exports/my-film_v1.mp4 -frames:v 1 qc/cuts/still_12.50s.png
```

The last frame of a clip. Check afterwards that the file exists:

```
ffmpeg -v error -y -sseof -0.5 -i 08_exports/my-film_v1.mp4 -update 1 qc/cuts/last.png
```

## Exact colour

ffmpeg's default conversion between video and RGB (a PNG, a raw pipe) loses about 1.5 levels of brightness each way round, and it adds up over passes. On every conversion, both ways, put `flags=accurate_rnd+full_chroma_int` in the `scale` filter, or `-sws_flags accurate_rnd+full_chroma_int` as an output option; before `-i` it does nothing. A filter that stays in `yuv420p`, like the ones below, converts nothing.

A frame of a take as a PNG, for `fix-frame` or for a measurement:

```
ffmpeg -v error -y -ss 2.00 -i 06_generations/S03_T02_720p.mp4 -frames:v 1 -vf "scale=in_color_matrix=bt709:in_range=tv:out_range=pc:flags=accurate_rnd+full_chroma_int,format=rgb24" qc/cuts/S03_T02_2.00s.png
```

`bt709` fits a take that is tagged so or not tagged at all; for one tagged `smpte170m` use `bt601` (`ffprobe -v error -select_streams v -show_entries stream=color_space -of csv=p=0 <take>`).

## Sound effects, bridges and pre-laps

The cut lays them (editor skill, "Sound effects"). ffmpeg only looks at a sound, shapes it, and shows what is under it.

- A picture of a sound's waveform, to see how many hits it holds and where to put `out_s`. The width is the file's whole length, so in a 1 s file a pixel is 1 ms:

```
ffmpeg -v error -y -i 07_edit/sfx/knock_v1.wav -filter_complex "color=white:s=1000x200[bg];[0:a]showwavespic=s=1000x200:colors=black[w];[bg][w]overlay" -frames:v 1 qc/cuts/knock_v1_wave.png
```

- A longer fade than the cut's own: write a new file and lay that one. Here the first 6 s of a bed, in over 0.5 s and out over its last 1.5 s:

```
ffmpeg -v error -i 07_edit/sfx/rain_v1.wav -af "atrim=end=6,afade=t=in:d=0.5,afade=t=out:st=4.5:d=1.5" 07_edit/sfx/rain_v1_faded.wav
```

- The action under an effect: a still of the rough cut at the effect's hit minus 0.2 s, at it, and plus 0.2 s (here 7.05, 7.25, 7.45). The hit's time in the cut is the shot's `start` plus the entry's `hit_at_s`, both in the `.edl.json`. Only a `file` entry has one: a range of a take has no `hit_at_s`, so take the time as `start` plus its `at_s`, where the range starts to play, and the stills from there. The action must show in one of them:

```
ffmpeg -v error -y -ss 7.05 -i 07_edit/roughcut_v3.mp4 -frames:v 1 qc/cuts/sfx_7.05.png
```

- Only for a sound that must stay at full level through a dip (editor skill, stage 13): mix it onto the dipped file, here at 7.25 s and -6 dB; the export is already near −14 LUFS, so set the level against it. `adelay` takes milliseconds, once per channel. `duration=first` ends the mix with the picture, `normalize=0` leaves the film's own mix as it is, and the picture is copied. Measure the true peak afterwards (the levels command above; over −1 dBTP, lower the sound and mix again), then run `story-shorts check-cuts <effects mix> --added-to <the file it was mixed onto>` (free):

```
ffmpeg -v error -y -i 08_exports/my-film_v1_dissolve.mp4 -i 07_edit/sfx/bell_v1.wav -filter_complex "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay=7250|7250,volume=-6dB[s];[0:a][s]amix=inputs=2:duration=first:normalize=0[a]" -map 0:v -map "[a]" -c:v copy -c:a aac -b:a 192k -movflags +faststart 08_exports/my-film_v1_sfx.mp4
```

## Captions for `DLG` or `TEXT` lines

`story-shorts export` captions the narration lines only. For lines spoken in a take, or on-screen text the brief asks for, write an SRT timed to the export, with the words from `01_story/script.md`:

```
1
00:00:00,500 --> 00:00:02,500
The attic door was locked.
```

Burn it in. The subtitles filter needs an ffmpeg built with libass (`ffmpeg -filters` lists `subtitles`). SRT styles use a 288-line-high canvas, so `MarginV=90` puts the text about a third of the way up a 9:16 frame, clear of the platforms' buttons. On 16:9, check the height on a still and keep the text inside the letterbox band.

```
ffmpeg -v error -y -i 08_exports/my-film_v1.mp4 -vf "subtitles=07_edit/text.srt:force_style='FontSize=14,Alignment=2,MarginV=90'" -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a copy -movflags +faststart 08_exports/my-film_v1_text.mp4
```

The look differs from the export's narration captions (libass's default font, not the cream serif), so keep these few.

## Dissolve or dip

A cross-dissolve between two shots is `edit.dissolve_s` on the incoming one, made by `story-shorts cut`. Use this recipe for a dip, or for a dissolve on a file that is already hand-made.

This joins the two sides of a cut in the latest hand-step file: the export, or the file the last hand step wrote (here the export, `my-film_v1.mp4`). It needs:
- `T`, the cut time: the incoming shot's `start` in the rough cut's `.edl.json`, here 12.50;
- `D`, the length: 0.5–1 s for a dissolve, here 0.5; a dip runs longer, 0.8–2 s in all.

The offset is `T - D`, here 12.00.

**First, in the rough cut (editor skill, stage 12):** no narration line may sound or be captioned from `T - D` to `T + D`. List each shot's start, then the lines whose whole recording overlaps the window. With jq installed, in bash (PowerShell 5.1 strips the inner quotes):

```
jq -r '.shots[] | "\(.id) \(.start)"' 07_edit/roughcut_v3.edl.json
jq -r '.narration[] | select(.at_s < 12.5 + 0.5 and .at_s + .dur_s > 12.5 - 0.5) | "\(.id) \(.at_s) \(.at_s + .dur_s)"' 07_edit/roughcut_v3.edl.json
```

Put your `T` and `D` in place of 12.5 and 0.5. No output means the window is clear. Without jq, read the `narration` list in the `.edl.json` and compare each `at_s` and `at_s + dur_s` with the window by hand.

```
ffmpeg -v error -y -i 08_exports/my-film_v1.mp4 -filter_complex "[0:v]split[v0][v1];[v0]trim=end=12.5,setpts=PTS-STARTPTS[va];[v1]trim=start=12.5,setpts=PTS-STARTPTS[vb];[va][vb]xfade=transition=fade:duration=0.5:offset=12.0[v];[0:a]asplit[a0][a1];[a0]atrim=end=12.5,asetpts=PTS-STARTPTS[aa];[a1]atrim=start=12.5,asetpts=PTS-STARTPTS[ab];[aa][ab]acrossfade=d=0.5[a]" -map "[v]" -map "[a]" -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k -movflags +faststart 08_exports/my-film_v1_dissolve.mp4
```

- **A dip** is the same command with `transition=fadeblack` (or `fadewhite`) and its own `D` in `duration`, `offset` and `acrossfade=d`.
- The result is `D` seconds shorter, and every time after `T` moves earlier by `D`. For a second join, run the recipe again on the new file, with the second cut time minus the first `D`.
- The sound crossfades over the same `D`: a narration line there fades and its burned captions ghost through the other shot's, which is why the window is cleared first. The music bed is crossfaded with itself shifted by `D`, so ask the user to listen at each join's time.

## Check the final file

```
ffprobe -v error -select_streams v -show_entries stream=width,height -of csv=p=0 08_exports/my-film_v1_dissolve.mp4
ffprobe -v error -show_entries format=duration -of csv=p=0 08_exports/my-film_v1_dissolve.mp4
```

Expect 720×1280 (9:16) or 1280×720 (16:9), and the rough cut's length minus every `D`. Then the levels command of [Look before you change anything](#look-before-you-change-anything) (loudness within 1 LU of the export's, true peak at or under −1 dBFS) and stills for the bars and the captions.

## Pitfalls

- **`-sseof -0.05` can write nothing and still exit 0.** It lands past the last frame. Use `-sseof -0.5 -update 1` and check that the file exists.
- **The `-ac 1` downmix reads about 3 dB hot.** It can make a track look as if it clips when it doesn't. Measure the stereo track as it is. For a mono figure, average the channels with `-af "pan=mono|c0=0.5*c0+0.5*c1"`.
- **`amix` without `normalize=0`** scales every input down, so the film's own mix drops when you add an effect.
- **ffmpeg never creates folders.** Make the output folder first.
- **`-c copy` cannot apply a filter.** Burning captions, a dissolve or a level change re-encodes the picture or the sound.
- **Hand work goes after the export.** `story-shorts export` reads the narration's times from the cut's edit list; a file you made by hand has none, so its export gets no captions and an unducked music bed.
- **Cut by frames, not seconds.** `story-shorts cut` trims picture and sound to the same frame count. Never rebuild the cut by hand with the concat demuxer and full-length clips: trimming sound by time and picture by frames leaves frame-rate gaps and padded silence at the cuts.
- **Windows paths.** ffmpeg is a Windows program even in Git Bash, so it does not understand `/c/...` paths. Use paths relative to the film folder, or `pwd -W`. In the subtitles filter, a drive letter's colon breaks the filter, so keep that path relative.
- **Check the cut before you change it.** `story-shorts check-cuts` needs the edit list that matches the file: run it on `roughcut_vN.mp4`, never on an export or a hand-made file.
