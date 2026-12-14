"""Generate both assessment examples using the CLI graph driver."""

import argparse
from pathlib import Path

from talentscout.cli import run
from talentscout.jobs import ProviderError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live",
        action="store_true",
        help="Authorize real API calls with configured unbilled credentials",
    )
    a = parser.parse_args()
    root = Path("samples") / ("live" if a.live else "demo")
    for name, request in [
        ("clear_request", "Data Analyst, Bangalore"),
        ("ambiguous_request", "Engineer, Texas"),
    ]:

        def answer(p, example=name):
            if p["kind"] == "approval":
                return p["plan"]
            if example == "clear_request":
                parser.exit(
                    1,
                    "Clear example unexpectedly requested clarification. Inspect the live model response before submitting this example.\n",
                )
            return "Mid-level Software Engineer, Austin, Texas"

        try:
            result = run(request, not a.live, 50, False, answer, root / name)
        except ProviderError as exc:
            parser.exit(2, f"{name}: {exc}\n")
        if not result.get("brief"):
            raise SystemExit(result["status"] + " " + " ".join(result["warnings"]))
        if a.live and not any("provider_total" in h for h in result["history"]):
            raise SystemExit(
                "Partial brief saved. No successful jobs response: "
                + " ".join(result["brief"]["notes"]["warnings"])
            )
        if name == "ambiguous_request" and not result["answers"]:
            parser.exit(
                1,
                "Ambiguous example completed without a clarification. Inspect the model's intake result before submitting this example.\n",
            )
        print(name, result["brief"]["summary"])


if __name__ == "__main__":
    main()
