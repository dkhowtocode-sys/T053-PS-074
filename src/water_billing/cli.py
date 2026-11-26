"""Command-line interface (CLI) for PS-074 Water and Sewerage Billing Engine."""

import argparse
import sys
from pathlib import Path
from .application.pipeline import BillingPipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="water-billing",
        description="PS-074 Municipal Water and Sewerage Billing Engine (T053-PS-074)",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # run-pipeline
    run_parser = subparsers.add_parser("run-pipeline", help="Run full end-to-end billing engine pipeline")
    run_parser.add_argument("--input-dir", type=str, default="data/input", help="Directory containing input CSV files")
    run_parser.add_argument("--output-dir", type=str, default="data/output", help="Directory to save generated CSV reports")
    run_parser.add_argument("--db-path", type=str, default="billing.db", help="Path to SQLite database file")

    # show-version
    subparsers.add_parser("version", help="Print engine version and metadata")

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "version":
        from . import __version__, __project_id__
        print(f"Water and Sewerage Billing Engine v{__version__} ({__project_id__})")
        return 0

    # Default to run-pipeline if no command specified
    input_dir = Path(getattr(args, "input_dir", "data/input"))
    output_dir = Path(getattr(args, "output_dir", "data/output"))
    db_path = getattr(args, "db_path", "billing.db")

    conn_file = input_dir / "connections.csv"
    read_file = input_dir / "readings.csv"
    pay_file = input_dir / "payments.csv"
    cmd_file = input_dir / "commands.csv"

    if not conn_file.exists():
        print(f"Error: {conn_file} not found.", file=sys.stderr)
        return 1

    print("=================================================================")
    print("PS-074 Municipal Water and Sewerage Billing Engine (T053-PS-074)")
    print("=================================================================")
    print(f"Input Directory  : {input_dir}")
    print(f"Output Directory : {output_dir}")
    print(f"Database         : {db_path}")
    print("Executing pipeline...")

    pipeline = BillingPipeline(db_path=db_path, output_dir=output_dir)
    stats = pipeline.run(
        connections_path=conn_file,
        readings_path=read_file,
        payments_path=pay_file,
        commands_path=cmd_file,
    )

    print("\nProcessing completed successfully!")
    print("-----------------------------------------------------------------")
    print(f"  Connections Registered  : {stats['total_connections']}")
    print(f"  Readings Ingested       : {stats['total_readings']}")
    print(f"  Bills Generated         : {stats['total_bills']}")
    print(f"  Anomalies Flagged       : {stats['total_anomalies']}")
    print(f"  Payment Collections     : {stats['total_collections']}")
    print(f"  Arrears Records         : {stats['total_arrears_records']}")
    print(f"  Enforcement Actions     : {stats['total_enforcement_records']}")
    print(f"  Audit Log Entries       : {stats['total_audit_records']}")
    print("-----------------------------------------------------------------")
    print(f"Reports written to: {output_dir.resolve()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

