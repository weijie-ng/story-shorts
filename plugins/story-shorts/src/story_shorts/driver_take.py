"""`story-shorts shot` on a driver shot: the paid edit of its approved render, and `--recover` for it.

The driver video is the textured render of stand-ins (driver_files); the driver model edits it into footage, with the
shot's prompt and references. Before anything is paid: the render is approved, unchanged since and marked face-free by
the user; its motion checks hold; what leaves the machine is printed; the cap holds; and a claim on disk (claims)
makes sure no second job is sent for the same take. The video is put on a public URL (source_host) only for the job.
Nothing is ever retried or resubmitted: a job that was sent is fetched with `--recover`."""
import contextlib
import dataclasses
import re
from pathlib import Path

from story_shorts import (characters, claims, conformance, driver_files, face_hooks, faces, film_facts, folders,
                          look_light, media, model_table, motion_check, outcomes, paid_results,
                          shot_fields, source_host, spend, take_gate, video_inputs,
                          video_models)
from story_shorts import shot as shot_cmd  # shot imports this module only when it meets a driver shot
from story_shorts.backends import video_backend_for
from story_shorts.model_docs import money
from story_shorts.project import ProjectError
from story_shorts.shotfile import append_take, takes, wants_audio

# the images of a character's folder that show a face: the portrait, the three-quarter head, or a photo named as one
# (their own photos in source/ count too: for a real person they are the identity reference)
FACE_IMAGE = re.compile(r"face|portrait|headshot|three[-_ ]?quarter", re.I)


def _backend(root, cfg):
    own = dataclasses.replace(cfg, backend="api", models={**cfg.models, "video": video_models.driver_model(cfg)})
    return video_backend_for(own, root)


def _driver_refusals(root: Path, shot, cfg, rec, allow_unapproved: bool) -> list:
    """Why the shot's driver cannot be sent, the one to settle first first: its approval, the user's word that it shows
    no real face, its motion checks (they may be newer than the approval), its length and its shape. [] when it can."""
    sid = shot.id
    p = driver_files.driver_paths(root, sid)
    state = driver_files.driver_state(root, sid)
    approve = f"after the user's yes, run `story-shorts approve {sid}:driver --face-free`"
    out = []
    if state == "missing":
        out.append(f"{sid} is a driver shot with no driver render yet: render it with `story-shorts driver {sid}`, "
                   f"check it and, {approve}")
    elif state == "unapproved":
        out.append(f"{sid}'s driver is not approved: check {shot_cmd._rel(root, p.mp4)} and, {approve}")
    elif state == "stale":
        out.append(f"{sid}'s driver changed after it was approved: check the new render and, {approve}")
    elif state == "review" and not allow_unapproved:
        out.append(f"{sid}'s driver was approved before an input changed: have the reviewer check it against the change "
                   f"and, {approve} (--allow-unapproved goes on anyway)")
    elif state == "review":
        print(f"warning: {sid}'s driver needs review: an input changed since its approval")
    if state != "missing" and not driver_files.is_face_free(root, sid):
        out.append(f"the user has not confirmed that {sid}'s driver shows no real face and no private text (printed "
                   f"names count): look at it with them and, after their yes, run `story-shorts approve {sid}:driver "
                   "--face-free`")
    if motion := motion_check.refusal(root, sid):
        out.append(motion)
    if state == "missing":
        return out
    seconds = driver_files.seconds(root, sid)
    if not seconds or not rec.min_s <= seconds <= rec.max_s:
        out.append(f"{sid}'s driver is {seconds or 0:g} s, but {rec.family} edits {rec.min_s} to {rec.max_s} s; change "
                   f"the shot's length and run `story-shorts driver {sid}` again")
    size = (driver_files.load(root, sid) or {}).get("size")
    if isinstance(size, list) and len(size) == 2 and not media.aspect_ok(*size, cfg.aspect):
        out.append(f"{sid}'s driver is {size[0]}x{size[1]}, not the film's {cfg.aspect}, and an edit keeps the source's "
                   f"shape; run `story-shorts driver {sid}` again")
    return out


def _face_images_first(root: Path, shot, data: dict, paths: list) -> tuple:
    """(the references with the face images of the real people shown first, those people, those of them of whom no
    face image is attached). Warns for each of the last: without one the model draws someone else."""
    spec = look_light.read_spec(root)
    real = film_facts.real_people(root)
    listed = shot_fields.shot_entry(root, shot.id).get("characters")
    if isinstance(listed, list):  # as written: the person with no picture at all is the one to warn about
        shown = [n for n in listed if isinstance(n, str)]
    else:
        shown = [d.name for d in characters.shot_characters(root, spec, shot.id, shot.prompt)]
        shown += [d.name for d in characters.character_dirs(root)
                  if d.name in real and characters.is_named(root, d, shot.prompt)]
    shown += [n for n in data.get("people") or [] if isinstance(n, str)]
    people = list(dict.fromkeys(n for n in shown if n in real))

    def face_of(path) -> "str | None":
        try:
            parts = Path(path).relative_to(root / folders.CHARACTERS).parts
        except ValueError:
            return None
        shows = len(parts) > 1 and (parts[1] == faces.SOURCE_DIR or FACE_IMAGE.search(Path(path).stem))
        return parts[0] if shows and parts[0] in people else None

    showing = [p for p in paths if face_of(p)]
    lacking = [n for n in people if n not in {face_of(p) for p in showing}]
    for name in lacking:
        print(f"warn  {shot.id} shows {name}, a real person, and no face image of them is attached: add one (such as "
              f"{folders.CHARACTERS}/{name}/portrait.png, or a photo crop with \"face\" in its name) to the shot's "
              f"\"attach\" in {folders.PROMPTS}/shots.json, then run `story-shorts prompts`")
    return showing + [p for p in paths if p not in showing], people, lacking


def _print_leaving(root, shot, rec, data_len: int, seconds: float, refs: list, people: list,
                   source_url: "str | None", tunnel: bool, review: "str | None") -> None:
    mp4 = shot_cmd._rel(root, driver_files.driver_paths(root, shot.id).mp4)
    to = f"OpenRouter and {rec.family}'s provider"
    if source_url:
        how = f"fetched by {to} from {source_url}, which you host: it stays public until you take it down"
    else:
        by = ("a temporary public Cloudflare quick tunnel on one random path" if tunnel else
              "--tunnel or --source-url (neither given: a real run needs one)")
        how = (f"over {by}, to {to}; anyone with the address can fetch it until the job is over and the tunnel "
               "closes")
    print(f"What leaves this machine for {shot.id} (nothing else in the film folder is sent):")
    print(f"  video   {mp4} ({data_len / 1e6:.1f} MB, {seconds:g} s): {how}")
    if refs:
        who = f"; photos or pictures of real people ({', '.join(people)}) may be among them" if people else ""
        print(f"  images  {', '.join(shot_cmd._ref_name(root, p) for p in refs)}: shrunk JPEGs inside the request, to "
              f"{to}{who}")
    print(f"  words   the prompt, to {to}")
    if review:
        print(f"  review  afterwards check-clip sends stills of each new take, with the film's character, prop and look "
              f"pictures, to the review model ({review}); --no-check leaves it out")
    print("  The providers keep what they receive under their own terms; story-shorts cannot delete it.")


def _price_line(cfg, rec, res: str, seconds: float) -> str:
    """Source seconds x (input + output price), as the record and [prices] give them."""
    both = cfg.prices.get(model_table.video_price_key(rec, res, edit=True), rec.edit_prices[res])
    output = cfg.prices.get(model_table.video_price_key(rec, res), rec.prices[res])
    split = (f"(US${money(both - output)} input + US${money(output)} output)" if 0 < output < both
             else f"US${money(both)} (input + output)")
    return f"price: {seconds:g} source s x {split} per source second = US${seconds * both:.2f} a take"


def _no_video(claim, video, root, sid: str, res: str, item: str) -> None:
    """What to do with the claim and the money after a call that gave no video."""
    if video.last_id is None:
        if video.may_have_started:
            print(f"the claim is kept ({shot_cmd._rel(root, claim.path)}): a job may exist and be billed. Check "
                  f"{claims.ACTIVITY}: if the job is there, story-shorts shot {sid} --recover <job id> --res {res}; only "
                  "if it is not, delete that file")
        else:
            claim.release()
            print("no job was made, so nothing was billed")
        return
    shot_cmd.record_billed_failure(root, "shot", item, video)
    if not video.recoverable:  # the job is over and will never give a video
        claim.done()


def run_shot(root: Path, shot, cfg, *, res, count, dry_run, check, video, refs, allow_unapproved, tunnel, source_url,
             retry_shape, allow_prompt_warnings, allow_missing_refs) -> list:
    """`count` takes of a driver shot, one edit of its approved driver each; returns the take ids made. It refuses in
    the order of every paid take (take_gate): shot.run_shot has made the first checks, then come the driver's own
    (_driver_refusals), then the prompt and reference gate. A dry run says each and still shows the price."""
    sid = shot.id
    if retry_shape:
        raise ProjectError("--retry-shape does not go with a driver shot: a paid driver take is never sent again on its "
                           "own")
    if tunnel and source_url:
        raise ProjectError("give --tunnel or --source-url, not both")
    rec = video_models.video_model_for(cfg, "driver")  # also refuses gflow and a model without the role
    estimate = shot_cmd.retake_estimate(root, cfg, shot, res, count, check)  # also rejects an unsupported res
    per_take = estimate.lines[0][1] / count
    seconds = estimate.seconds  # the driver render's length, else the shot's
    refusals = _driver_refusals(root, shot, cfg, rec, allow_unapproved)
    data = driver_files.load(root, sid) or {}  # {} only for a shot with no render yet
    mp4 = driver_files.driver_paths(root, sid).mp4
    blob = mp4.read_bytes() if data and mp4.is_file() else None
    if not refusals and not driver_files.cleared(data, blob or b""):  # judge the very bytes that are sent
        refusals = [f"{sid}'s driver changed while it was being read; run the command again"]
    if refusals and not dry_run:
        raise ProjectError(refusals[0])
    ref_paths, dropped = shot_cmd._frame_refs(root, shot, 0, rec) if refs else ([], [])
    ref_paths, people, lacking = _face_images_first(root, shot, data, ref_paths)
    if dropped:
        print(f"note: {sid} sends at most {rec.max_images} reference images, so these are left out: "
              + ", ".join(dropped))
        shot_cmd._dropped_prop_warnings(root, shot, dropped, rec.family)
    model = video_models.driver_model(cfg)
    print(f"{sid}: driver take on {rec.family} ({model}), {seconds:g} s of driver video, {res}, {count} take(s), "
          f"{len(shot.prompt.split())}-word prompt, backend: {cfg.backend}")
    if ref_paths:  # the order can differ from "attach" (faces first), and a prompt may name images by number
        print("reference images, in the order sent: "
              + ", ".join(f"{i} {shot_cmd._ref_name(root, p)}" for i, p in enumerate(ref_paths, 1)))
    for text in refusals:  # a dry run only: a real one has stopped
        take_gate.refuse(text, dry_run)
    take_gate.before_take(root, sid, [sid], ref_paths, dry_run=dry_run, refs=refs,
                          allow_prompt_warnings=allow_prompt_warnings, allow_missing_refs=allow_missing_refs)
    face_hooks.shot_warnings(root, [sid], refs=ref_paths, said=lacking)  # the driver itself the user cleared of faces
    if blob is not None:
        _print_leaving(root, shot, rec, len(blob), seconds, ref_paths, people, source_url, tunnel,
                       cfg.models["review"] if check else None)
    if dry_run:
        try:
            claims.check(root, f"{sid}_{res}")
        except ProjectError as e:
            take_gate.refuse(str(e), dry_run)
        print(spend.format_estimate(estimate.lines, root, cfg))
        print(_price_line(cfg, rec, res, seconds))
        print("dry run: nothing sent")
        return []
    if not (tunnel or source_url):
        raise ProjectError(f"{rec.family} fetches the driver video itself, so it must be on a public https URL while the "
                           "job runs: add --tunnel (a temporary Cloudflare quick tunnel from this machine; needs "
                           "cloudflared) or --source-url <https URL of this same file, hosted by you>. --dry-run needs "
                           "neither. Nothing was sent.")
    print(_price_line(cfg, rec, res, seconds))
    media.require_ffmpeg()  # the length and shape checks need it: stop before the paid call
    video = video or _backend(root, cfg)  # a missing key stops here, before any tunnel or spend
    dest = root / folders.GENERATIONS
    dest.mkdir(parents=True, exist_ok=True)
    audio = wants_audio(root, sid)
    ref_note = ", ".join(shot_cmd._ref_name(root, p) for p in ref_paths) or "none"
    made = []
    label = f"{sid}_{res}"
    with claims.working(root, label), source_host.hosted(blob, source_url) as public_url:
        claims.check(root, label)  # before the cap is asked: an unfinished job says to recover, not to raise the cap
        sent = driver_files.keep_sent(root, sid, blob)  # check-clip compares the takes with exactly this
        for i in range(count):
            if i:
                outcomes.check_stop(root, [sid])
            # the take id is this run's until the video is on disk: a recovery meanwhile gets its own
            with shot_cmd.held_take(root, sid) as tid:
                item = f"{sid}_{tid}_{res}"
                target = dest / f"{item}.mp4"
                with spend.reserve(root, cfg, per_take, item):
                    claim = claims.acquire(root, label, shot_cmd._rel(root, target), per_take, driver=sent)
                    video.job, video.may_have_started = claim, False
                    try:
                        url = public_url()
                        video_inputs.guard(root, ref_paths)
                        print(f"{sid} take {i + 1}: sending to {rec.family} (a take often takes 5 to 20 minutes; run it "
                              "in the background)", flush=True)
                        cost = video.edit(url, shot.prompt, res, target, refs=ref_paths, audio=audio, seconds=seconds)
                    except BaseException:  # Ctrl+C included: the claim goes only when no job can exist
                        if video.may_have_started:
                            print(f"{sid}: stopped after the request was sent. Do not run the shot again; fetch the job "
                                  f"with story-shorts shot {sid} --recover --res {res}", flush=True)
                        else:
                            claim.release()
                            print(f"{sid}: nothing was submitted", flush=True)
                        raise
                    if cost is None:
                        _no_video(claim, video, root, sid, res, item)
                        print(f"{sid} take {i + 1}: no video; stopping ({len(made)} of {count} take(s) made)")
                        break
                    result = conformance.check_video(target, cfg.aspect, seconds, audio=audio, task="edit", model=rec,
                                                     res=res)
                    cost_note = f"; {video.cost_note}" if video.cost_note else ""
                    # money first: the spend line is written before the take row
                    spend.record(root, "shot", item, cost,
                                 result.detail(f"{cfg.backend}, driver edit {seconds:g}s{shot_cmd.shape_note(video)}"
                                               f"{cost_note}"),
                                 extra={**result.fields("edit", model, res), "job_id": video.last_id,
                                        "route": "driver", "prompt_words": len(shot.prompt.split())})
                if result.refused:
                    shot_cmd.keep_wrong_shape(root, f"{sid} {tid}", target, result.refused, cfg.aspect)
                    claim.done()
                    print(f"{sid} take {i + 1}: wrong shape; stopping ({len(made)} of {count} take(s) made)")
                    break
                append_take(root, sid, tid, res, f"{cfg.backend} US${cost:.3f}, {model}, {seconds:g}s, driver edit, "
                            f"{driver_files.sent_note(sent)}, refs {ref_note}{shot_cmd.shape_note(video)}"
                            f"{shot_cmd.id_note(video)}")
                claim.done()  # only now is the job in the film
                made.append(tid)
                print(f"saved  {shot_cmd._rel(root, target)}  (US${cost:.3f})", flush=True)
    if check:  # after the tunnel is closed
        for tid in made:
            shot_cmd._check_take(root, sid, tid)
    return made


def _sent_seconds(root, sid: str, sent: "str | None") -> "float | None":
    """The length of the driver a job was sent, or None when the film does not hold it."""
    paths = driver_files.sent_paths(root, sid, sent)
    data = driver_files.read(root, paths) if paths else None
    return (data or {}).get("duration_s")


def _log_real_cost(root: Path, log: list, job_id: str, cost: float) -> None:
    """The log holds job `job_id`, perhaps at the estimate of a wait that gave up; the provider now says it cost `cost`.
    A correction line brings the job's lines to that (paid_results.settled reads them as one), and there is none when
    they are there already, so the job is counted once however often it is fetched."""
    lines = [e for e in log if claims.logged([e], job_id)]
    over = round(cost - sum(e["usd"] for e in lines), 6)
    if not over:
        print("its cost is already in the spend log")
        return
    spend.record(root, "recover", str(lines[0].get("item")), over,
                 f"the job cost US${cost:.3f}, not the US${cost - over:.3f} logged; interaction {job_id}",
                 extra={"job_id": job_id, "corrects": job_id})
    print(f"the provider charged US${cost:.3f}; the spend log now says so")


def recover_take(root: Path, shot, cfg, job_id: str, *, res, check, dry_run, video=None) -> "str | None":
    """Fetch a driver take's job that was sent earlier, without sending anything new, and save it as a take; returns
    its take id (None when there is nothing to fetch, or for a dry run). With no `job_id` the claim says which job.
    A job that is still running is waited for. It is counted once in the spend log, at what the provider says it
    cost."""
    cfg = dataclasses.replace(cfg, backend="api")  # an id comes from the model's own provider, whatever the toml names
    rec = video_models.video_model_for(cfg, "driver")
    spend._check_res(res, rec)
    with claims.working(root, f"{shot.id}_{res}"):  # two recoveries at once would save and count the job twice
        return _recover(root, shot, cfg, rec, job_id, res, check, dry_run, video)


def _recover(root: Path, shot, cfg, rec, job_id: str, res: str, check: bool, dry_run: bool, video) -> "str | None":
    sid = shot.id
    label = f"{sid}_{res}"
    record = claims.read(root, label)
    if record and record["state"] == "done":
        record = None
    if not job_id:
        if record is None:
            raise ProjectError(f"no unfinished job is recorded for {sid} at {res}; with a job id: story-shorts shot "
                               f"{sid} --recover <job id> --res {res}")
        job_id = record.get("job_id")
        if not job_id:
            if record["state"] != "claimed":
                raise ProjectError(claims.refusal(label, record))
            if not dry_run:
                claims.Claim(root, label, record).release()
            print(f"{sid}: the run stopped before it sent anything, so nothing was billed and there is nothing to fetch")
            return None
    rows = takes(root, sid)
    in_row = re.compile(rf"(?:, id |recovered from ){re.escape(job_id)}(?![\w-])")
    have = next((t for t in rows if in_row.search(t.notes)), None)
    known = bool(record) and record.get("job_id") == job_id  # a job this film is known to have sent
    # a record with no id takes the given one only when that job is new to the film: an older job is not the lost one
    unnamed = bool(record) and not record.get("job_id") and not have and not claims.logged(spend.entries(root), job_id)
    mine = record if known or unnamed else None
    claim = claims.Claim(root, label, mine) if mine else None
    if have:
        if claim and not dry_run:
            claim.done()
        print(f"{sid}: job {job_id} is already in the film as {have.take}; nothing to fetch")
        return have.take
    wanted = Path(mine["out"]).stem.split("_")[1] if mine else None
    with contextlib.ExitStack() as run:  # the take id is this run's until its video is on disk, as in run_shot
        tid = (shot_cmd.free_take(root, sid, wanted) if dry_run
               else run.enter_context(shot_cmd.held_take(root, sid, wanted)))
        return _fetch(root, shot, cfg, rec, job_id, res, check, dry_run, video, tid,
                      claim, mine["estimate_usd"] if mine else None, mine.get("driver") if mine else None, known)


def _fetch(root: Path, shot, cfg, rec, job_id: str, res: str, check: bool, dry_run: bool, video, tid: str, claim,
           estimate_usd, sent: "str | None", known: bool) -> "str | None":
    """Fetch job `job_id` into take `tid`; `sent` is the digest of the driver the job was sent, when a record says."""
    sid = shot.id
    out = root / folders.GENERATIONS / f"{sid}_{tid}_{res}.mp4"
    print(f"{sid}: recovering job {job_id} as {shot_cmd._rel(root, out)} (already submitted: no new job)")
    if dry_run:
        print(spend.format_estimate([(f"{sid} check-clip review x1", cfg.prices["review_call"])], root, cfg) if check
              else "nothing paid is sent")
        print("dry run: nothing sent")
        return None
    media.require_ffmpeg()
    seconds = _sent_seconds(root, sid, sent) or driver_files.seconds(root, sid) or shot.duration
    video = video or _backend(root, cfg)
    video.job = claim
    cost = video.resume(job_id, res, seconds, out)
    log = spend.entries(root)
    logged = claims.logged(log, job_id)
    if cost is None:
        if video.billed and not logged:
            shot_cmd.record_billed_failure(root, "shot", out.stem, video, recover_hint=False)
        elif video.job_state == "gone" and known and not logged:  # it ran and was not fetched: probably billed
            spend.record(root, "shot", out.stem, estimate_usd,
                         f"unconfirmed: the job expired before it was fetched; interaction {job_id}",
                         extra={"no_video": True, "recoverable": False, "job_id": job_id})
        elif video.job_state and logged and job_id not in paid_results.over_jobs(log):
            # the log still advises a recovery, on the line of a run that stopped waiting: take that back, at no cost
            item = next(str(e.get("item")) for e in log if claims.logged([e], job_id))
            spend.record(root, "recover", item, 0.0,
                         f"the job is {video.job_state}: nothing to recover; interaction {job_id}",
                         extra={"recoverable": False, "job_id": job_id})
            print(f"the estimate already logged for it stays, and counts under the cap: {claims.ACTIVITY} shows whether "
                  "the job was billed")
        if video.job_state and known:  # it will never give a video: the shot may be sent again
            claim.done()
        kept = (f"; {shot_cmd._rel(root, claim.path)} is kept, so the shot is not sent again"
                if claim and claim.state != "done" else "")
        raise ProjectError(f"{sid}: could not recover {job_id}; no take was logged{kept}")
    audio = wants_audio(root, sid)
    result = conformance.check_video(out, cfg.aspect, seconds, audio=audio, task="edit", model=rec, res=res)
    if logged:
        if video.cost_note:  # no figure from the provider: the line in the log stands
            print("its cost is already in the spend log")
        else:
            _log_real_cost(root, log, job_id, cost)
    else:
        cost_note = f"; {video.cost_note}" if video.cost_note else ""
        spend.record(root, "shot", out.stem, cost,
                     result.detail(f"{cfg.backend}, driver edit {seconds:g}s, recovered{cost_note}"),
                     extra={**result.fields("edit", video_models.driver_model(cfg), res), "job_id": job_id,
                            "route": "driver"})
    if result.refused:
        shot_cmd.keep_wrong_shape(root, f"{sid} {tid}", out, result.refused, cfg.aspect)
        if claim:
            claim.done()
        raise ProjectError(f"{sid}: the recovered video is {result.refused}, not the film's {cfg.aspect}; no take was "
                           "logged")
    named = f", {driver_files.sent_note(sent)}" if sent else ""
    append_take(root, sid, tid, res, f"recovered from {job_id}, driver edit{named}")
    if claim:
        claim.done()
    print(f"saved  {shot_cmd._rel(root, out)}  (recovered)", flush=True)
    if check:
        shot_cmd._check_take(root, sid, tid)
    return tid
