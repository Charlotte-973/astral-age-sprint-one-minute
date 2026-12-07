# BUILD NOTES — Astral Age Sprint: One Minute of Star Magic

Slug: `u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c`
Built: 7 Des 2026, ~17:16–17:30 WIB. Status: **BUILD SELESAI, belum submit, belum ada repo GitHub.**

## What it is

A 60.9-second vertical pilot for an 80s New Age space magic fantasy series.
One original hooded traveller (dark violet robe, glowing sigil on the chest,
wooden staff with a crystal orb, face in shadow with two glowing eyes) travels
through 8 distinct shots: sigil halo close-up → ringed planet ridge → sigil
portal opening → crystal field → chrome pyramid → orb burst → star bridge to a
circular portal gate → finale before the great portal sun (callback to shot 1).
Every pixel is drawn procedurally in code (Python + PIL/numpy, `generate_video.py`);
the score is synthesized from scratch in pure Python (detuned-saw pads through
an FFT lowpass, Cmaj9 → Am9 → Fmaj9 → Gadd9, soft pluck arpeggio with feedback
delay, low drone). No borrowed images, music, logos, or characters.

## Variant duel (3 sheets rendered at 540x960, judged on the 5 jury criteria)

- **A — violet-magenta nebula + gold chrome — PEMENANG.** Strongest 80s New Age
  airbrush mood (the canonical purple/magenta + cyan palette), traveller pops
  best against the bright sky, opening close-up is the strongest hook, all 8
  shots distinct, gold pyramid and cyan sigils read clean at tile size.
- B — teal-cyan deep space + silver chrome. Clean and striking, but reads more
  cold sci-fi / deep sea than warm 80s New Age fantasy; traveller lower contrast.
- C — rose-amber dawn nebula + copper chrome. Warm and distinctive, but the
  nebula reads dusty rather than cosmic and the dark robe blends into the
  rose background (weakest character contrast).
- Fix applied after the duel: shot 6's gate was a plain square outline (read like
  a UI box); replaced with a circular portal ring + bright core. Duel sheets kept
  at `/tmp/astral/sheet-{A,B,C}.jpg` (not part of the repo).

## Pipeline

`generate_video.py full --variant A` → 8 stills 1080x1920 → synth score WAV
(60.93 s) → 8 zoompan push-in clips (248 frames each, z 1.00→1.11) → xfade
0.75 s chain → H.264 + AAC mux → `video.mp4` → `keyframes.jpg` built with the
EXACT commands from `competition.yaml` (ffprobe duration + awk sampling loop +
`tile=4x2` at `-q:v 3`). Sampling times 3.806 / 11.419 / 19.031 / 26.644 /
34.256 / 41.869 / 49.481 / 57.094 s land within 0.35 s of each shot's clean
centre, far from the crossfades. Full build took 5m57s on this VM.

## Verification

### 1. ffprobe video.mp4 — PASS
- Video: H.264, 1080x1920, 30 fps, duration 60.900 s (in the 30–90 s range)
- Audio: AAC, duration 60.882 s (present; `volumedetect`: mean −14.6 dB,
  max −1.0 dB; `silencedetect` at −50 dB / 1.0 s: no silence — the score plays
  through the whole video)
- Size: 23,592,261 bytes = 22.5 MiB (≤ 100 MiB), plain file, not Git LFS

### 2. keyframes.jpg — PASS (viewed)
- 1004x886 px, 139,915 bytes (≤ 1,048,576), built with the exact competition
  commands from `video.mp4`.
- Viewed the sheet: 8 stills, all different; traveller in the first still
  (close-up hook) and back in the last (finale callback); no black/empty
  frames, no glitches, no text, no watermark. Each still is a real frame of a
  shot that plays (slow push-in), not a flash frame.

### 3. main.py reproduction — PASS
- `main.py` is stdlib-only (`os`, `shutil`): copies `keyframes.jpg` to
  `$MAKEFUN_OUTPUT_DIR/entry.png` and prints the path (the exact example from
  `competition.yaml`).
- Simulated the grader: copied the entry to a temp dir, `chmod` read-only,
  ran as user `nobody` with `python3 -P -S -s` and `cwd=/`, twice — once with
  `MAKEFUN_OUTPUT_DIR` set and once with the default `/output`. Both wrote
  `entry.png`: 139,915 bytes (≤ 1 MiB), 1004x886 px (≤ 1024x1024).
  (Two test-only permission hiccups on the VM's own `/tmp` dirs were fixed by
  chmod; the entry itself needed no change.)

### 4. Repo contents (this file's checklist)
- `video.mp4`, `keyframes.jpg`, `main.py` (only Python entrypoint in root),
  `LICENSE` (MIT), `README.md` (make.fun badge template), `generate_video.py`
  (full generator source), `BUILD_NOTES.md` (this file).
- No `still-*.png` in the repo (deleted after the sheet build; the generator
  also removes them now), no `__pycache__`, no other entrypoint.

## Notes for submit (parent)
- Repo name in README badges is a placeholder (`Charlotte-973/astral-age-sprint-one-minute`);
  update if the real repo name differs. Referral code left out of the badge link.
- `git init` + local commit done in this directory; **no remote added, nothing pushed,
  no submit performed** — that is the parent's step.
- Known limits: stills are flat-vector procedural art (no photoreal detail);
  the score is a synth pad, not a mixed master. The judge only sees the sheet,
  so the stills carry the entry.
