"""Reads the reports in docs/sample-reports.md, so that tests can compare them with real ones."""

import re
from pathlib import Path

DOCUMENT = Path(__file__).parents[1] / "docs" / "sample-reports.md"


def sample_report(number: int) -> str:
    return samples_under(f"### {number}. ")[0]


def sample_line_about_saving(number: int) -> str:
    return samples_under("### Saving the evidence\n")[number - 1]


def sample_line_about_saving_times(number: int) -> str:
    return samples_under("### Saving the measurements\n")[number - 1]


def samples_under(heading: str) -> list[str]:
    section = DOCUMENT.read_text().split(heading)[1].split("\n### ")[0]
    return re.findall(r"^```text\n(.*?)^```", section, re.MULTILINE | re.DOTALL)
