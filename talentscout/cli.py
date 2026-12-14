import argparse
import json
from pathlib import Path

from langgraph.types import Command

from .graph import build, config, inputs
from .jobs import ProviderError
from .models import Plan
from .report import markdown


def export(result, directory):
    b = result["brief"]
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    data = {
        "brief": b,
        "evidence": b["evidence"],
        "run_notes": b["notes"],
        "request": {"request": result["request"], "source": b["notes"]["source"]},
    }
    data["clarification"] = result["answers"]
    for key, value in data.items():
        (directory / (key + ".json")).write_text(
            json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    (directory / "brief.md").write_text(markdown(b), encoding="utf-8")


def run(request, demo, target, approval, responder, output):
    initial = inputs(request, demo, prefs={"target": target}, approval=approval)
    g = build(demo)
    cfg = config(initial)
    result = g.invoke(initial, cfg)
    while result.get("__interrupt__"):
        answer = responder(result["__interrupt__"][0].value)
        result = g.invoke(Command(resume=answer), cfg)
    if "brief" in result:
        export(result, output)
    return result


def interactive(p):
    if p["kind"] == "clarification":
        return input("\n".join(p["questions"]) + "\n> ")
    print(json.dumps(p["plan"], indent=2))
    while True:
        reply = input("Enter to approve, cancel, or paste edited plan JSON: ").strip()
        if not reply or reply == "cancel":
            return reply or p["plan"]
        try:
            return Plan.model_validate_json(reply).model_dump()
        except ValueError:
            print("Invalid plan. Check the field types and bounds.")


def main():
    parser = argparse.ArgumentParser(description="TalentScout AI")
    parser.add_argument("--request", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--demo", action="store_true")
    parser.add_argument("--approve", action="store_true")
    parser.add_argument("--target", type=int, default=50, choices=range(1, 301), metavar="1-300")
    parser.add_argument("--out", default="exports")
    a = parser.parse_args()
    try:
        r = run(a.request, not a.live, a.target, a.approve, interactive, a.out)
    except (ProviderError, ValueError, ImportError) as e:
        parser.exit(2, str(e) + "\n")
    if "brief" not in r:
        parser.exit(1, r["status"] + " " + " ".join(r["warnings"]) + "\n")
    if r["status"] != "Complete":
        details = " ".join(r["brief"]["notes"]["warnings"])
        parser.exit(1, f"{r['status']}. {details}\nPartial brief saved in {a.out}\n")
    print(r["brief"]["notes"]["source"], r["brief"]["summary"], f"Files in {a.out}", sep="\n")


if __name__ == "__main__":
    main()
