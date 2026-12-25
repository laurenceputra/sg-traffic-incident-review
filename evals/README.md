# Testing the workflow

## Separate the three questions

1. Can the program detect missing inputs, reproduce calculations, preserve originals and generate the correct output? Run the unit and integration tests. The all-offence test uses a synthetic test pattern and supplied observations. It cannot prove interpretation of video.
2. Can a vision agent distinguish the intended behaviours and preserve uncertainty in a controlled scene? Use the 75 schematic cases. Renderings show five moments, with a plate strip for each view. These are intentionally clearer than real photographs.
3. Can the agent operate on unlabelled real dashcam clips in a new workspace? Run a separate, private, independently adjudicated set. Preserve the exact software revision and model settings. Never commit video, plates, identifiers or private evaluation records.

## Reproduce the schematic score

Run from the repository root with OUT set to a new empty folder outside it.

```bash
python3 evals/generate.py "$OUT"
python3 evals/score.py "$OUT/key.json" evals/results/run1.json evals/results/run2.json evals/results/run3.json
```

This rescoring reuses the saved answers. For a fresh blind run expose only the PNGs, prompts, family checklists and rules. Hide the generator, all result files and scoring key. Use three fresh agent contexts with independently shuffled orders. The recorded orders use Python random.Random(1), random.Random(2) and random.Random(3) on the prompts list. Ask for one JSON array containing id, decision (confirm, review, discard), plate (empty when unreadable) and a brief observation per sheet. The teal target is the subject. Treat A and B as contiguous and each plate strip as an independent original view. Score against the key after all answers are saved. A trial is one case judgement. A full run consists of 75 judgements in a shared context. Repetition does not create 225 unique scenarios.

## 25 December 2026 baseline

Three blind GPT-6.2 Sol Low runs over the same 75 generated sheets matched all 225 expected decisions. There were 90 confirmations, 90 review outcomes and 45 negatives. All confirmed plates matched. Of 180 readable plate presentations, 179 were transcribed correctly. One run misread a digit in a bus-lane case already held for review. The remaining 45 presentations had hidden plates. See [summary](results/summary.json). The evaluation used the development checklists before subsequent real-footage clarifications.

Test the following separately on real footage before making any reliability claim. Use fixed, independently labelled cases for each of the 15 routes with clear positives, clear negatives, genuine uncertainty, difficult plates and cross-clip identity. Include corrections, interruptions, competing writers and broad scans. Measure time and human prompts as well as decisions. Target zero wrong confirmations, zero incorrect confirmed plates, every required check and artifact verified, every ambiguous case correctly escalated and at least 95 percent of clear cases completed without help. Report counts and denominators separately by offence. Do not pool simulated and real scores.
