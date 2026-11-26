"""Universal test runner for PS-074 Water and Sewerage Billing Engine.

Runs all unit, integration, and acceptance tests with zero external dependencies.
Compatible with standard library unittest and pytest.
"""

import sys
import unittest
from pathlib import Path

# Ensure src is in python path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))


def main():
    print("=================================================================")
    print("Running PS-074 Automated Test Suite (Unit, Integration, Acceptance)")
    print("=================================================================\n")

    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(ROOT / "tests"), pattern="test_*.py")

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    print("\n-----------------------------------------------------------------")
    print(f"Total Tests Run : {result.testsRun}")
    print(f"Failures        : {len(result.failures)}")
    print(f"Errors          : {len(result.errors)}")
    print(f"Skipped         : {len(result.skipped)}")
    print("-----------------------------------------------------------------")

    if result.wasSuccessful():
        print("ALL TESTS PASSED SUCCESSFULLY! (100% BUSINESS RULE COMPLIANCE)")
        return 0
    else:
        print("TESTS FAILED.")
        return 1


if __name__ == "__main__":
    sys.exit(main())

