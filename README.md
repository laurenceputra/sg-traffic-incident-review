# Singapore traffic incident review

Turn Singapore dashcam footage into a draft incident report with timestamps, full-frame photos and the video clips that connect the vehicle to the incident. The skill covers [15 incident types](skills/singapore-traffic-video-review/references/offence_slugs.tsv), including parking, lane changes, unsafe overtaking and road hogging. It never submits a report.

**You are responsible for the accuracy of every report you submit.** Watch the originals. Check the full registration and follow the same vehicle through every clip. Verify the date, time, location, road markings and applicable rule. Review every attachment and recalculate any speed estimate. Correct or omit anything you cannot substantiate, even when the skill says `confirmed` or validation passes.

## Model choice

This skill has been tested mainly with **GPT-6.2 Sol Low**. You can use other vision-capable models. Different models, reasoning settings and even repeated runs can produce different plate readings, interpretations, timestamps and evidence selections.

The [recorded evaluation](evals/README.md) used 75 synthetic scenarios across three runs. One readable plate was misread in a case held for review. These results do not establish accuracy on real dashcam footage. The automated tests check workflow behaviour and file integrity. They cannot tell whether a vehicle committed an offence.

## Set up locally

You need a vision-capable agent that can inspect images, read files and run shell commands. Install Git, Python 3.10 or newer with `venv`, and FFmpeg 5.1 or newer including `ffprobe`. Google Drive is optional.

Run these commands in Bash on Linux or macOS. The short test processes generated footage without a model, a Drive account or your own video.

```bash
git clone https://github.com/laurenceputra/sg-traffic-incident-review.git
cd sg-traffic-incident-review
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p 'test_standalone.py'
```

For [Codex](https://learn.chatgpt.com/docs/build-skills), link the reviewer once from the repository root. If you already installed it, check the existing entry before adding another. Other agents can load the [review instructions](skills/singapore-traffic-video-review/SKILL.md) directly from the checkout.

```bash
mkdir -p "$HOME/.agents/skills"
ln -s "$PWD/skills/singapore-traffic-video-review" "$HOME/.agents/skills/"
```

Keep this checkout in place. Start the agent from a shell with the virtual environment active so its `python3` can import Pillow. In a new shell, reactivate with `. .venv/bin/activate` from the repository root.

## Review your first incident

1. Create a private folder outside this repository. Copy in the original clip, its paired camera view if available and any adjacent clips needed to follow the vehicle. Keep the originals unchanged.
2. Use filenames such as `20261201_120000_NF.mp4` (front) and `20261201_120000_NR.mp4` (rear). The timestamp is the clip start in Singapore local time. The reviewer also supports `EF` and `ER` pairs. Check the dashcam clock before relying on it.
3. Open that folder in your agent. Adapt this example to the actual filename, time and suspected behaviour.

> Use $singapore-traffic-video-review to review 20261201_120000_NF.mp4 at 8 seconds for possible parking on double yellow lines. Check the paired footage and verify the plate. Complete the report and evidence if supported. Ask me about any fact you cannot verify.

If asked to confirm a detail, reply in the same case. The reviewer reopens the evidence and continues once the required facts are supported. A checksum alone never confirms a plate. If the session is lost, keep the original clips and records and [resume with the same case ID](skills/singapore-traffic-video-review/references/methods/corrections.md).

| Result | Where to look |
| --- | --- |
| Unresolved incident | `candidates.tsv` contains the outstanding question. No new final evidence is created. |
| Confirmed incident | `driving_violations_report.txt` lists the offence photo, any clearer plate photo and the supporting clips. Check the separate Markdown working for a calculated speed. |
| Files from the latest operation | `traffic_outputs.json` lists [records and evidence](skills/singapore-traffic-video-review/references/outputs.md) with sizes and hashes. |

Keep footage, plates, reports and configuration out of Git and public issues. Check what your chosen agent sends to its model provider before sharing footage.

## Optional Google Drive setup

Install the companion alongside the reviewer only if you need shared storage. Your agent needs authenticated Google Drive and Google Docs access. The Python scripts run offline.

1. Create three private folders for source clips, reports and evidence, plus one blank Google Doc for coordinating writers.
2. From the repository root, run the commands below once to link the companion and create a private working folder.
3. Replace the four placeholders in `$RUN/storage.json` with the respective folder and document IDs. Keep credentials out of the file.
4. Start requests with `$singapore-traffic-google-drive` and give the agent the working folder. The [Drive procedure](skills/singapore-traffic-google-drive/references/publish.md) covers staging, uploading, verification and interrupted transfers. Check that `drive_complete` is true and that validation passed for every confirmed case.

```bash
ln -s "$PWD/skills/singapore-traffic-google-drive" "$HOME/.agents/skills/"
RUN="$(mktemp -d "$HOME/traffic-review.XXXXXX")"
cp skills/singapore-traffic-google-drive/examples/drive.example.json "$RUN/storage.json"
echo "$RUN"
```

## Development

Run `python -m unittest discover -s tests -v` for the full offline suite. See [contributing](CONTRIBUTING.md), [changes](CHANGELOG.md) and the [MIT license](LICENSE).
