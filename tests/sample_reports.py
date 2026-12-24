"""Reads the reports in docs/sample-reports.md, so that tests can compare them with real ones."""

import re
from pathlib import Path

DOCUMENT = Path(__file__).parents[1] / "docs" / "sample-reports.md"


def sample_report(number: int) -> str:
    samples = re.findall(r"^```text\n(.*?)^```", DOCUMENT.read_text(), re.MULTILINE | re.DOTALL)
    return str(samples[number - 1])
