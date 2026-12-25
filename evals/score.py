"""Score visual decisions independently of structural and real-video tests."""
import argparse
from collections import Counter
import json
from pathlib import Path


def indexed(path):
    data = json.loads(path.read_text())
    result = {x["id"]: x for x in data}
    if len(result) != len(data) or not data:
        raise ValueError("Empty or duplicate evaluation IDs")
    return result


def score(key, trials):
    truth = indexed(key)
    if len(truth) != 75 or len({(x["slug"], x["variant"]) for x in truth.values()}) != 75:
        raise ValueError("Require 15 offences and five separate scenarios each")
    if len({p.resolve() for p in trials}) != len(trials):
        raise ValueError("Use separate run files")
    counts = Counter()
    misses = []
    for n, path in enumerate(trials, 1):
        observed = indexed(path)
        if observed.keys() != truth.keys():
            raise ValueError("Different set of cases")
        for i, want in truth.items():
            response = observed[i]
            state, plate = response["decision"], response["plate"]
            if state not in ("review", "confirm", "discard") or not response["reason"].strip():
                raise ValueError("Unscorable decision for " + i)
            counts["decisions"] += 1
            counts["decision_matches"] += state == want["decision"]
            counts["plate_field_matches"] += plate == want["plate"]
            counts["readable"] += bool(want["plate"])
            counts["readable_exact"] += bool(want["plate"]) and plate == want["plate"]
            counts["expected_review"] += want["decision"] == "review"
            counts["correct_review"] += state == want["decision"] == "review"
            counts["confirmed"] += state == "confirm"
            counts["false_confirmations"] += state == "confirm" and want["decision"] != "confirm"
            counts["wrong_confirmed_plates"] += state == "confirm" and plate != want["plate"]
            if state != want["decision"] or plate != want["plate"]:
                misses.append(dict(run=n, id=i, slug=want["slug"], variant=want["variant"],
                                   decision_correct=state == want["decision"], plate_correct=plate == want["plate"]))
    return {"scope":"Synthetic schematic decisions only", "runs":len(trials),
            "totals":dict(counts), "discrepancies":misses}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", type=Path)
    parser.add_argument("trials", type=Path, nargs="+")
    args = parser.parse_args()
    print(json.dumps(score(args.key, args.trials), indent=2))
