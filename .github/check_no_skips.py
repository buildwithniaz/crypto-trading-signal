"""Fail if pytest skipped any tests or ran none.

uv run python .github/check_no_skips.py test-results.xml
"""

import sys
import xml.etree.ElementTree as ET


def main(path: str) -> int:
    suites = list(ET.parse(path).getroot().iter("testsuite"))
    tests = sum(int(suite.get("tests", 0)) for suite in suites)
    skipped = sum(int(suite.get("skipped", 0)) for suite in suites)
    print(f"{tests} tests, {skipped} skipped")
    if tests == 0 or skipped:
        print("Every selected test must run. Is the database on?", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
