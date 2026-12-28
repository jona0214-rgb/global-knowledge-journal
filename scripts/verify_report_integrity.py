"""Check all changed report bundles, not historical files."""
import argparse
from pathlib import Path

from report_pipeline.publication_gate import verify_changed_reports

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--cached", action="store_true")
    modes.add_argument("--base")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    count = verify_changed_reports(root, ["--cached"] if args.cached else [args.base, "HEAD"])
    print(f"Verified {count} new/changed report bundles.")
