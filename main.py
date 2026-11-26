"""Main entrypoint for PS-074 Water and Sewerage Billing Engine.

Run default pipeline:
    python main.py

Run with custom paths:
    python main.py run-pipeline --input-dir data/input --output-dir data/output
"""

import sys
from pathlib import Path

# Add src to python path for direct execution
sys.path.insert(0, str(Path(__file__).parent / "src"))

from water_billing.cli import main

if __name__ == "__main__":
    sys.exit(main())

