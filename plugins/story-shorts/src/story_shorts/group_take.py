"""`story-shorts shot G01`: one paid call for a group of consecutive shots, split back into ordinary takes.

A model whose record says it can cut within a take (`cuts_in_take`) makes the whole group in one video with hard cuts
at planned times. The video is kept as paid for in 06_generations/_groups/. It is then cut at the cuts it really made
into one take per shot (`<shot>_T##_<res>.mp4`, a row in that shot's Takes table), so `cut`, `check-clip`, `flaw`,
`restore`, `edit` and chaining work on each piece as on any take. Behaviour comes from the model record, never from a
model name."""
import contextlib
import dataclasses
import json
import re
from pathlib import Path
from typing import NamedTuple, Sequence

from story_shorts import (conformance, face_hooks, folders, grouping, media, outcomes, records, shotfile, spend,
                          stored_requests, take_gate, timing, video_inputs, video_models)
from story_shorts.backends import ROLES_R2V, frame_roles, video_backend_for
from story_shorts.backends import openrouter
from story_shorts.project import ProjectError, find_root, load_config
from story_shorts.shot import (RAW, _alone_has_own_start, _alone_sends_group_refs, _check_frames_approved, _check_take, _chain_start, _plan,
                               _ref_name, _rel, approval_refusal, held_take, id_note, keep_wrong_shape, record_billed_failure, shape_note)

# provisional, set from the live test in tests/live/test_group_takes.py (see camera/references/happywan-facts.md)
PROVISIONAL_CUT_MIN_STEP = 8.0  # grey levels: the smallest frame-to-frame change that counts as a cut
PROVISIONAL_CUT_RATIO = 3.0     # and it must be this many times the mean change in the rest of the window


class Cut(NamedTuple):
    planned_s: float
    found_s: float
    found: bool
    step: float


def _num(x: float) -> str:
    return f"{round(x, 2):g}"


def _cant_cut(gid: str, caps) -> ProjectError:
    return ProjectError(f'{gid}: {caps.family} cannot cut within a take, so its shots cannot share a call. Take "group" '
                        f"out of {folders.PROMPTS}/shots.json (one take per shot), then run story-shorts prompts")


def find_cuts(clip, planned: Sequence[float], search_s: float) -> list:
    """Where the video really cuts, near each planned time.

    For each planned time b, the window is [b - search_s, b + search_s]; the cut is the frame with the largest
    grey change there. It counts as found when that change is at least PROVISIONAL_CUT_MIN_STEP and at least
    PROVISIONAL_CUT_RATIO times the mean change in the rest of the window. Otherwise it is not found and sits at
    its plan. Found cuts stay in order: one that would not come after the cut before it, or would pass the next
    planned cut, is not found."""
    from story_shorts import check_clip

    d, fps, _first, _pictures = check_clip.frame_series(clip)
    out: list = []
    prev = 0.0
    for k, b in enumerate(planned):
        nxt = planned[k + 1] if k + 1 < len(planned) else None
        idx = [i for i in range(len(d)) if b - search_s <= (i + 1) / fps <= b + search_s]
        best = max(idx, key=lambda i: d[i], default=None)
        cut = Cut(float(b), float(b), False, 0.0)
        if best is not None:
            step = d[best]
            rest = [d[i] for i in idx if i != best]
            mean_rest = sum(rest) / len(rest) if rest else 0.0
            at = (best + 1) / fps
            if (step >= PROVISIONAL_CUT_MIN_STEP and step >= PROVISIONAL_CUT_RATIO * mean_rest and at > prev
                    and (nxt is None or at < nxt)):
                cut = Cut(float(b), at, True, step)
            else:
                cut = Cut(float(b), float(b), False, step)
        out.append(cut)
        prev = cut.found_s
    return out


def _min_s(root: Path, sid: str) -> "int | None":
    try:
        data = json.loads((Path(root) / timing.TIMING_FILE).read_text(encoding="utf-8"))
        return int(data["shots"][sid]["min_s"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _job_id(tail: str) -> "str | None":
    """The call's id from a note tail or a spend detail: ', id X' on a live run, ', recovered from X' on a recovery."""
    for key in (", id ", ", recovered from "):
        if key in tail:
            return tail.rsplit(key, 1)[1].split(",")[0].split(";")[0]
    return None


def split_group(root, g, caps, cfg, raw: Path, rid: str, res: str, *, cost: float, tail: str) -> list:
    """Cut the group video `raw` into one take per member; returns [(sid, take)].

    `tail` is the shape note and the id note (and ", recovered from <id>" on a recovery). Rows are written only after
    every piece was cut, so a failed cut leaves no half-run."""
    root = Path(root)
    gid, members = g.id, list(g.members)
    planned = [float(m.end) for m in members[:-1]]
    cuts = find_cuts(raw, planned, caps.cut_search_s)
    length = media.clip_duration(raw)
    for k, c in enumerate(cuts):
        if not c.found:
            print(f"warning: {gid} {rid}: no cut found within {_num(caps.cut_search_s)} s of {_num(c.planned_s)} s "
                  f"(between {members[k].id} and {members[k + 1].id}); split at the plan. Check both pieces by eye.")
    bounds = [0.0, *[c.found_s for c in cuts], length]
    min_piece = 1.0 / media.FPS
    for i, m in enumerate(members):
        if bounds[i + 1] - bounds[i] < min_piece:
            raise ProjectError(f"{gid} {rid}: the cut before {m.id} landed at the end of the video; no pieces were "
                               f"logged. The group is kept at {_rel(root, raw)}")
    gen = root / folders.GENERATIONS
    pieces = []
    with contextlib.ExitStack() as held:  # each piece's id is this run's until its file is cut
        for i, m in enumerate(members):
            pieces.append({"shot": m.id, "take": held.enter_context(held_take(root, m.id)), "from_s": bounds[i],
                           "to_s": bounds[i + 1], "planned_s": m.dur, "length_s": bounds[i + 1] - bounds[i],
                           "trim_s": None, "planned_from": m.start, "planned_to": m.end})
        for p in pieces:
            media.cut_segment(raw, gen / f"{p['shot']}_{p['take']}_{res}.mp4", p["from_s"], p["to_s"])

    tol = caps.cut_tol_s
    total = float(g.total)
    n = len(members)
    for i, p in enumerate(pieces):
        trim = p["length_s"] > p["planned_s"] + tol
        p["trim_s"] = p["planned_s"] if trim else None
        share = cost * p["planned_s"] / total
        of = f"US${cost:.3f}" if cost else "the group's recovered call"
        notes = (shotfile.piece_note(gid, rid, i + 1, n, p["from_s"], p["to_s"], p["planned_from"], p["planned_to"])
                 + f", {cfg.backend} US${share:.3f} of {of}, {cfg.models['video']}, {p['planned_s']}s"
                 + (f", trim {p['planned_s']}s" if trim else "") + tail)
        shotfile.append_take(root, p["shot"], p["take"], res, notes)

    for k, c in enumerate(cuts):
        if abs(c.found_s - c.planned_s) <= tol:
            continue
        diff = c.found_s - c.planned_s
        a, b = members[k], members[k + 1]
        print(f"warning: {gid} {rid}: the cut between {a.id} and {b.id} landed at {_num(c.found_s)} s, "
              f"{_num(abs(diff))} s {'after' if diff > 0 else 'before'} its plan ({_num(c.planned_s)} s).")
    for j, p in enumerate(pieces):  # every piece off its plan, the last one too: a short video shortens only that piece
        sid, plan, got = p["shot"], p["planned_s"], p["length_s"]
        if got > plan + tol:
            print(f"{sid}'s piece runs {_num(got)} s against {plan} s planned; its row has trim {plan}s, so the "
                  "cut keeps the narration in sync.")
        elif got < plan - tol:
            need = _min_s(root, sid)
            more = (f" If its narration needs more than {_num(got)} s (min_s in {timing.TIMING_FILE} is {need}), "
                    "retake it alone or rerun the group." if need else "")
            print(f"{sid}'s piece runs {_num(got)} s against {plan} s planned ({_num(plan - got)} s short). "
                  f"A trim cannot lengthen it.{more}")
        if j > 0 and cuts[j - 1].planned_s - cuts[j - 1].found_s > tol:
            early = cuts[j - 1].planned_s - cuts[j - 1].found_s
            print(f"{sid} opens {_num(early)} s before its planned beat; write head {_num(early)}s in its row "
                  "to start it on the beat.")

    sidecar = {"group": gid, "run": rid, "res": res, "clip": _rel(root, raw),
               "job": _job_id(tail), "cost_usd": cost, "seconds": total,
               "cuts": [{"after": members[k].id, "before": members[k + 1].id, "planned_s": c.planned_s,
                         "found_s": round(c.found_s, 3), "found": c.found, "step": round(c.step, 2)}
                        for k, c in enumerate(cuts)],
               "pieces": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in p.items()
                           if k not in ("planned_from", "planned_to")} for p in pieces]}
    records.update_json(shotfile.group_sidecar(root, gid, rid, res), lambda d: sidecar, default={}, kind=dict)
    times = [f"{_num(c.found_s)}s" for c in cuts]
    at = ", ".join(times[:-1]) + (" and " if len(times) > 1 else "") + times[-1]
    shotfile.append_group_run(root, gid, rid, res, [(p["shot"], p["take"]) for p in pieces],
                              f"{cfg.backend} US${cost:.3f}, {cfg.models['video']}, {_num(total)}s, cuts at {at}{tail}")
    return [(p["shot"], p["take"]) for p in pieces]


def _split_kept(root, g, caps, cfg, raw: Path, rid: str, res: str, *, cost: float, tail: str) -> list:
    """split_group, and when it fails say where the paid video is kept and how to split it again with no new spend."""
    try:
        return split_group(root, g, caps, cfg, raw, rid, res, cost=cost, tail=tail)
    except Exception as e:
        print(f"{g.id} {rid}: the paid video is kept at {_rel(root, raw)} and was not split ({e}). Split it again, "
              f"with no new call and no new spend: {_resplit_line(g.id, rid, res)}")
        raise


def _resplit_line(gid: str, rid: str, res: str) -> str:
    return f"story-shorts shot {gid} --recover {rid} --res {res}"


def _check_pieces(root, gid: str, rid: str, made: list) -> None:
    """Check each piece as a take of its shot, then the group. A paid group is never lost to a failed check."""
    for sid, tid in made:
        _check_take(root, sid, tid)
    from story_shorts import check_group

    try:
        check_group.check_group(root, gid, rid)
    except ProjectError as e:
        print(f"{gid} {rid}: check failed: {e}")


def _windows(g) -> str:
    return ", ".join(f"{m.id} {m.start}-{m.end}s" for m in g.members)


def _load(root, gid, cfg=None, backend=None):
    cfg = cfg or load_config(root)
    if backend:
        cfg = dataclasses.replace(cfg, backend=backend)
    caps = video_models.video_model_for(cfg, "frames")  # also refuses gflow + a model gflow cannot run
    if not caps.cuts_in_take:
        raise _cant_cut(gid, caps)
    return cfg, caps


def run_group(root, gid, *, res=None, count=1, backend=None, dry_run=False, check=True, video=None, refs=True,
              allow_unapproved=False, skip_test=False, allow_prompt_warnings=False, allow_missing_refs=False) -> list:
    """Make `count` runs of group `gid`, one backend call each; returns the run ids made. Every refusal comes before
    any key is read or any call made. It holds every member's lock (take_gate.paying)."""
    members = [m.id for m in shotfile.parse_group(Path(root), gid).members]
    with take_gate.paying(root, members, dry_run):
        return _run_group(root, gid, res=res, count=count, backend=backend, dry_run=dry_run, check=check, video=video,
                          refs=refs, allow_unapproved=allow_unapproved, skip_test=skip_test,
                          allow_prompt_warnings=allow_prompt_warnings, allow_missing_refs=allow_missing_refs)


def _run_group(root, gid, *, res, count, backend, dry_run, check, video, refs, allow_unapproved, skip_test,
               allow_prompt_warnings, allow_missing_refs) -> list:
    root = Path(root)
    if count < 1:
        raise ProjectError("--count must be at least 1")
    cfg, caps = _load(root, gid, backend=backend)
    g = shotfile.parse_group(root, gid)
    grouping.check_group_now(root, gid, caps)
    take_gate.first_checks(root, [m.id for m in g.members], dry_run)
    res = res or caps.test_res
    durations = {m.id: m.dur for m in g.members}
    est = spend.estimate_group(cfg, durations, res)  # also rejects an unsupported res
    no_test = (f"{gid} has no {caps.test_res} test run yet, and a group is the take that costs most to get wrong. "
               f"Run it at {caps.test_res} first (story-shorts shot {gid}), or pass --skip-test to go straight to {res}")
    needs_test = (res != caps.test_res and not skip_test
                  and not any(r.res == caps.test_res for r in shotfile.group_runs(root, gid)))
    if needs_test and not dry_run:
        raise ProjectError(no_test)

    shot_like = g.as_shot()
    if not refs and g.mode == "r2v":
        raise ProjectError(f"{gid} is a reference group, so --no-refs would leave it nothing to send")
    chain, files = _plan(root, shot_like, caps)
    unapproved = approval_refusal(dry_run, _check_frames_approved, root, gid, files, allow_unapproved)
    n_frames = len(files) + (1 if chain else 0) if g.mode == "i2v" else 0
    top = caps.max_two_frames_s if g.mode == "i2v" and n_frames == 2 else caps.max_s
    if not caps.min_s <= g.total <= top:
        two = "with a start and an end frame " if top < caps.max_s else ""
        raise ProjectError(f"{gid} is {g.total}s, but a clip {two}runs {caps.min_s}-{top} s: change the members' "
                           f'"dur" in {folders.PROMPTS}/shots.json, then run `story-shorts prompts`')
    if g.mode == "r2v":
        roles = ROLES_R2V
        print(f'{gid}: reference order, as in "attach" (the group prompt names them as Image 1, Image 2, ...): '
              + ", ".join(f"{i} {_ref_name(root, p)}" for i, p in enumerate(files, 1)))
    else:
        roles = frame_roles(n_frames, 0)
        left_out = grouping.group_attach(grouping.load_spec(root), gid) if refs else []  # the members' references
        if left_out:
            print(f"note: {gid} sends its frames only: {caps.family} takes frames or references, not both, so its "
                  f"{len(left_out)} reference image(s) are left out. Frames carry the look and the cast of the first "
                  "shot; the later shots rest on the words alone.")
    names = ([f"last frame of kept {g.chain_from} take"] if chain else [])
    names += [f"ref {_ref_name(root, p)}" for p in files] if g.mode == "r2v" else [p.name for p in files]
    print(f"{gid}: group of {len(g.members)} shots ({_windows(g)}), {g.mode}, {g.total}s, {res}, {count} run(s), "
          f"{len(g.prompt.split())}-word prompt, inputs: {', '.join(names)}, backend: {cfg.backend}")
    take_gate.before_take(root, gid, [m.id for m in g.members], files, takes_refs=g.mode == "r2v", dry_run=dry_run,
                          refs=refs, group_prompt=g.prompt, allow_prompt_warnings=allow_prompt_warnings,
                          allow_missing_refs=allow_missing_refs)
    face_hooks.shot_warnings(root, [m.id for m in g.members], frames=files if g.mode == "i2v" else [],
                             refs=files if g.mode == "r2v" else [], chain=chain)
    if unapproved:
        raise unapproved
    if dry_run:
        if needs_test:
            print(f"note: {no_test}")
        print(spend.format_estimate(spend.group_estimate_lines(cfg, gid, durations, res, count, check), root, cfg))
        print(spend.retake_text(est, gid, durations, res))
        print("dry run: nothing sent")
        return []

    media.require_ffmpeg()  # the chain frame, the split and the clip checks need it: stop before the paid call
    video = video or video_backend_for(cfg, root)  # a missing key stops here, before any spend
    images = list(files)
    if chain:
        _, clip, take = chain
        images.insert(0, _chain_start(root, gid, g.chain_from, clip, take))
    made = []
    audio = shotfile.wants_audio(root, *(m.id for m in g.members))
    for i in range(count):
        if i:
            outcomes.check_stop(root, [m.id for m in g.members])
        with shotfile.held_run(root, gid) as rid:  # this run's until its video is on disk, in _groups/ or _raw/
            raw = shotfile.group_clip(root, gid, rid, res)
            raw.parent.mkdir(parents=True, exist_ok=True)
            item = f"{gid}_{rid}_{res}"
            wait = (f"a {caps.family} take can take up to {openrouter.poll_timeout_s(g.total) // 60} minutes; "
                    "run it in the background" if caps.long_wait else "this can take a few minutes")
            print(f"{gid} run {i + 1}: sending {g.total} s to the {cfg.backend} backend ({wait})", flush=True)
            with spend.reserve(root, cfg, est.group_usd, item):  # one run's price, the whole group against the cap
                video_inputs.guard(root, images)
                cost = video.generate(g.prompt, images, roles, res, g.total, raw, audio=audio)
                if cost is None:
                    record_billed_failure(root, "shot", item, video)
                    print(f"{gid} run {i + 1}: no video; stopping ({len(made)} of {count} run(s) made)")
                    break
                result = conformance.check_video(raw, cfg.aspect, g.total, audio=audio, task="frames", model=caps,
                                                 res=res)
                size = result.refused
                # money first: one spend line for the whole group, before the split and any row
                cost_note = getattr(video, "cost_note", "")  # set when the cost is an estimate
                spend.record(root, "shot", item, cost,
                             result.detail(f"{cfg.backend}, group of {len(g.members)}, {g.total}s{shape_note(video)}"
                                           f"{id_note(video)}" + (f"; {cost_note}" if cost_note else "")),
                             extra={**result.fields("frames", cfg.models["video"], res), "group": gid, "run": rid,
                                    "shots": [m.id for m in g.members], "seconds": g.total,
                                    **stored_requests.spend_extra(video)})
            if size:
                stored_requests.forget(root, cfg, video)  # before the file is moved
                keep_wrong_shape(root, f"{gid} {rid}", raw, size, cfg.aspect)
                print(f"{gid} run {i + 1}: wrong shape; stopping ({len(made)} of {count} run(s) made)")
                break
        pieces = _split_kept(root, g, caps, cfg, raw, rid, res, cost=cost, tail=f"{shape_note(video)}{id_note(video)}")
        stored_requests.forget(root, cfg, video)
        made.append(rid)
        print(f"saved  {_rel(root, raw)}  (US${cost:.3f}, {g.total} s)", flush=True)
        print(f"{gid} {rid}: " + ", ".join(f"{s} {t} {p['from_s']:.2f}-{p['to_s']:.2f} s"
                                           for (s, t), p in zip(pieces, _sidecar_pieces(root, gid, rid, res))))
        if check:
            _check_pieces(root, gid, rid, pieces)
    return made


def _sidecar_pieces(root, gid, rid, res) -> list:
    try:
        return json.loads(shotfile.group_sidecar(root, gid, rid, res).read_text(encoding="utf-8"))["pieces"]
    except (OSError, ValueError, KeyError):
        return []


def recover_group(root, gid, interaction_id, *, res, check=True, dry_run=False, video=None) -> "str | None":
    """Save the video of an earlier group call that was billed but gave none, and split it; returns the run id (None
    for a dry run). No spend line is written: the call's billed line is already in the spend log."""
    root = Path(root)
    cfg, caps = _load(root, gid)
    g = shotfile.parse_group(root, gid)
    spend._check_res(res, caps)
    stored_requests.refuse_deleted(root, gid, interaction_id)
    with contextlib.ExitStack() as run:  # the id is this run's until its video is on disk
        rid = shotfile.next_free_run(root, gid) if dry_run else run.enter_context(shotfile.held_run(root, gid))
        raw = shotfile.group_clip(root, gid, rid, res)
        print(f"{gid}: recovering interaction {interaction_id} as {_rel(root, raw)} (already billed: no new spend)")
        if dry_run:
            n = len(g.members)
            print(spend.format_estimate([(f"{gid} check-clip review x{n}", n * cfg.prices["review_call"]),
                                         (f"{gid} group check review x1", cfg.prices["review_call"])], root, cfg)
                  if check else "nothing paid is sent")
            print("dry run: nothing sent")
            return None
        media.require_ffmpeg()  # for the split
        video = video or video_backend_for(cfg, root)
        raw.parent.mkdir(parents=True, exist_ok=True)
        if not video.recover(interaction_id, raw):
            raise ProjectError(f"{gid}: could not recover {interaction_id}; no take was logged")
        import shutil

        size = conformance.check_video(raw, cfg.aspect,
                                       lenient=not (shutil.which("ffmpeg") and shutil.which("ffprobe"))).refused
        if size:
            stored_requests.forget(root, cfg, video, interaction_id)  # before the file is moved
            keep_wrong_shape(root, f"{gid} {rid}", raw, size, cfg.aspect)
            raise ProjectError(f"{gid}: the recovered video is {size}, not the film's {cfg.aspect}; no take was logged")
    pieces = _split_kept(root, g, caps, cfg, raw, rid, res, cost=0.0, tail=f", recovered from {interaction_id}")
    stored_requests.forget(root, cfg, video, interaction_id)
    print(f"saved  {_rel(root, raw)}  (recovered, no new spend)", flush=True)
    if check:
        _check_pieces(root, gid, rid, pieces)
    return rid


def resplit_group(root, gid, rid, *, res, check=True, dry_run=False) -> "str | None":
    """Split the group video of run `rid`, kept in 06_generations/_groups/ and paid for, that was never split into
    takes (the split failed). No call and no spend line: the call's own line is already in the spend log. Returns the
    run id (None for a dry run)."""
    root = Path(root)
    cfg, caps = _load(root, gid)
    g = shotfile.parse_group(root, gid)
    spend._check_res(res, caps)
    raw = shotfile.group_clip(root, gid, rid, res)
    if not raw.is_file():
        raise ProjectError(f"{gid}: no kept video {_rel(root, raw)} for run {rid} at {res}; nothing to split")
    if any(r.run == rid for r in shotfile.group_runs(root, gid)) or shotfile.group_sidecar(root, gid, rid, res).exists():
        raise ProjectError(f"{gid} {rid} is already split into takes (see ## Runs in {folders.PROMPTS}/{gid}.md)")
    print(f"{gid}: splitting the kept {_rel(root, raw)} again (already billed: no new call, no new spend)")
    if dry_run:
        print("dry run: nothing sent")
        return None
    media.require_ffmpeg()  # for the split
    cost, job = 0.0, None
    for e in spend.entries(root):
        if e.get("group") == gid and e.get("run") == rid:
            cost = float(e.get("usd") or 0.0)
            job = _job_id(str(e.get("detail", "")))
    tail = f", split again from {rid}" + (f", id {job}" if job else "")
    pieces = _split_kept(root, g, caps, cfg, raw, rid, res, cost=cost, tail=tail)
    print(f"saved  {_rel(root, raw)}  (split again, no new spend)", flush=True)
    if check:
        _check_pieces(root, gid, rid, pieces)
    return rid


def group_estimate(root, cfg, shot, res):
    """The estimate for retaking a shot of a group, alone or as the whole group again (spend.GroupEstimate)."""
    g = shotfile.parse_group(Path(root), shot.group)
    return spend.estimate_group(cfg, {m.id: m.dur for m in g.members}, res)


def retake_options(root, cfg, caps, shot, res) -> str:
    """What to say when a shot of a group is asked for on its own: both ways to retake it, each with its cost."""
    root = Path(root)
    gid = shot.group
    g = shotfile.parse_group(root, gid)
    durations = {m.id: m.dur for m in g.members}
    est = group_estimate(root, cfg, shot, res)
    sid = shot.id
    if _alone_sends_group_refs(root, shot):
        how, add = "the group's references and its reference map, as the group sends them", ""
    elif shot.chain_from:
        how = "a chain frame from the piece before it, so it may not match its neighbours"
        add = "; add --with-refs to send the group's references instead"
    elif _alone_has_own_start(shot):
        how, add = "its own start frame", "; add --with-refs to send the group's references instead"
    else:
        how, add = ('it has no chain frame, so set "chain": true on it first, or add --with-refs to send the '
                    "group's references"), ""
    return (f"{sid} is in group {gid}. Choose one:\n"
            f"  retake it alone: story-shorts shot {sid} --alone   (US${est.alone_usd[sid]:.2f} for {durations[sid]} s "
            f"at {res}; {how}{add})\n"
            f"  rerun the group: story-shorts shot {gid}   (US${est.group_usd:.2f} for {g.total} s at {res}; "
            f"all {len(g.members)} shots come out again)")


def run(args) -> int:
    gid = args.shot
    if args.retry_shape:  # a group is one frames call: its request sets the shape
        from story_shorts import shot as shot_cmd

        shot_cmd.check_retry(args.retry_shape, "frames")
    if args.alone or args.with_refs:
        raise ProjectError(f"--alone and --with-refs are for one shot; {gid} is a group")
    if args.recover:
        if not args.res:
            raise ProjectError("--recover needs --res: the resolution the lost take was made at")
        if re.fullmatch(r"R\d+", args.recover):  # a run whose video is kept and paid for: split it again
            resplit_group(find_root(), gid, shotfile.canon_run(args.recover), res=args.res, check=not args.no_check, dry_run=args.dry_run)
            return 0
        if args.count != 1 or args.backend == "gflow":
            raise ProjectError("--recover saves one run from the API that made the call; leave out --count and --backend gflow")
        recover_group(find_root(), gid, args.recover, res=args.res, check=not args.no_check, dry_run=args.dry_run)
        return 0
    made = run_group(find_root(), gid, res=args.res, count=args.count, backend=args.backend, dry_run=args.dry_run,
                     check=not args.no_check, refs=not args.no_refs, allow_unapproved=args.allow_unapproved,
                     skip_test=args.skip_test, allow_prompt_warnings=args.allow_prompt_warnings,
                     allow_missing_refs=args.allow_missing_refs)
    return 1 if not args.dry_run and len(made) < args.count else 0
