import argparse
import os

from fastmcp.exceptions import ToolError

from .server import gemini, mcp, run_evaluation
from .sheets import Sheets


def main():
    parser = argparse.ArgumentParser(description="Tres Viae MCP server and maintenance commands")
    parser.add_argument(
        "command",
        choices=[
            "serve",
            "init-sheets",
            "migrate-cache",
            "migrate-calibration",
            "evaluate",
            "check-google",
        ],
        nargs="?",
        default="serve",
    )
    command = parser.parse_args().command
    try:
        if command == "serve":
            mcp.run(
                transport="http",
                host=os.getenv("HOST", "127.0.0.1"),
                port=int(os.getenv("PORT", "8080")),
                path="/mcp",
                stateless_http=True,
            )
        elif command == "init-sheets":
            with Sheets() as store:
                store.prepare(initialize=True)
            print("Tres Viae worksheets initialized. Run migrate-calibration on legacy data.")
        elif command == "migrate-calibration":
            with Sheets() as store:
                changed = store.migrate_calibration()
            print(
                "Calibration headers added." if changed else "Calibration headers already present."
            )
        elif command == "migrate-cache":
            with Sheets() as store:
                changed = store.migrate_cache()
            print("Extended AnalysisHistory J1:O1." if changed else "Daily header already present.")
        elif command == "check-google":
            with Sheets() as store:
                store.prepare()
                store.default_personality()
            print("Sheets OK. Checked headers and default personality.", flush=True)
            gemini.check_generation()
            print(f"Gemini generation OK ({gemini.model}).")
        else:
            report = run_evaluation()
            print(f"Evaluated {report['evaluated']}, skipped {len(report['skipped'])}.")
            print(f"Calibration reviews: {len(report['calibration'])}.")
            if any(item["reason"] == "history_unavailable" for item in report["skipped"]):
                raise SystemExit("Some Yahoo requests failed. Re-run to process missing results.")
    except ToolError as exc:
        raise SystemExit(str(exc)) from None
