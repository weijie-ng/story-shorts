# Photoreal films, real people and driver shots

Read the part your stage points to. The consistency pilot applies only to a photoreal or mixed film, or one with real people; the driver sections apply to any `driver` shot. A stylised film with invented characters and no `driver` shot needs nothing here.

## Contents
- The consistency pilot
- A driver shot: approving the render
- A driver shot: the paid take

## The consistency pilot

A few shots, finished to paid takes, show whether faces, props and the room hold from shot to shot while a change of route or reference is still cheap. No command refuses full-scale work without it, so you hold this gate: **no full set of blockouts, stand-ins, clays or drivers, and no full paid pass, before the user approves the pilot.**

1. **Pick 2 or 3 shots** that together hold one room, one key prop and one face, plus the busiest shot with several people. Every real person appears in them at the smallest face size the shot list gives that person.
2. **Take only what they need** through stages 7 to 10: that room's blockout, their stand-ins, their driver renders or clays (approved as in stage 9) and their prompts. The stage 6 references come first. A `blender` shot among them must also pass the route pilot's test (the take kept the clay's framing, set and motion).
3. **Make the takes** through the cost gate. `shot` warns that there is no approved animatic; that is expected here.
4. **Compare two models** on one pilot shot. For a `driver` shot, set `[models] driver` in `story-shorts.toml` to the other HappyWan model (`alibaba/happywan` or `alibaba/happywan-prime`), quote and make the same take, and set it back to the one the user picks. Show each model's per-second price (director skill, "Cost gate"). Have the camera record the comparison take that is not picked with `take reject ... --test`, so it does not count against the shot.
5. **Measure and review.** For each take, `story-shorts check-faces <clip> --expect <ids>` (free, local) scores each real person against their photos; `story-shorts check-faces --setup` downloads its models once, so tell the user first. A score is a lead, never a verdict: it cannot judge hair, closed eyes or animals, is weak for young children, and reads a face under 60 px as `untrusted`, which is never a pass (have layout frame tighter). Have the reviewer look at the takes and report likeness per person.
6. **Show the user** the takes side by side, with the real photo beside each face, the likeness results, anything that differs in the prop or room, and what was spent.
7. **On a yes**, have the camera mark the picked takes (`story-shorts take keep <shot> <take>`), then run `story-shorts approve pilot --shots S01,S04` with the pilot's shot ids; it records their kept takes. Log the route and model under `## Decisions`. `story-shorts status` shows the gate. **On a no**, change the route, a reference, the blocking or the model, say which, and run the pilot again; the stop rule of stage 11 applies to its takes too.

## A driver shot: approving the render

Layout blocks the shot, renders it with `story-shorts driver <shot>` and clears `story-shorts check-motion <shot>` (its skill has the order, including the library the film needs once). Everything here is free. The video model copies this render closely, faults included, so a fault the user sees now costs nothing and one seen in the take costs another take.

1. Have the reviewer check the render.
2. Show the user `03_blender/shots/<shot>/driver/<shot>_driver.mp4` and its sheet, and ask two questions: is the render approved, and does any real face or private text show in it (a photo on a wall, a printed name)? The paid take may put the file on a public URL.
3. After the yes, with their own confirmation that neither shows, run `story-shorts approve <shot>:driver --face-free`. A paid take is refused without that record, and approving again without `--face-free` takes it back. If something does show, layout removes it and renders again.
4. `approve` refuses while a must-fix motion flag is open: layout fixes it. Pass `--override "<reason>"` only when the user decides to accept the flag, in their words.

A render that changed after the approval is stale: check it and approve it again.

## A driver shot: the paid take

1. The camera runs `story-shorts shot S01 --dry-run`. It needs no key or host, and says what a real run would still refuse.
2. Show the user the estimate and **what leaves the machine**: the driver video (to OpenRouter and the model's provider), the shot's reference images as shrunk JPEGs and the prompt; then `check-clip` sends stills of the take and reference pictures to the review model. story-shorts cannot delete the providers' copies.
3. Ask how the video is hosted while the job runs. `--tunnel` serves only that one file from this machine through a temporary Cloudflare quick tunnel (no account; needs `cloudflared`, which `story-shorts doctor` checks). `--source-url <https URL>` uses the user's own host, which must return the approved mp4 itself; they take it down afterwards. No free file hosts.
4. After the yes, the camera runs it **once**, in the background: `story-shorts shot S01 --tunnel` (or `--source-url`). A take often takes 5 to 20 minutes (one film, provisional).
5. A stopped or interrupted run may still be running and billed. **Never run it again.** `story-shorts shot S01 --recover --res 480p` (the resolution it was sent at) fetches it at no new charge; fetch soon, since jobs expire within days. `story-shorts status` lists such jobs, and says when to check the provider's activity page first; one it calls `Paid job running` still has its command: wait.
6. `check-clip` compares the take's camera and prop sizes with the driver (`cannot judge` means look yourself). On a framing flag that is real, one retake with the firmer framing sentence (camera skill), through the cost gate; ask the user before any other.
