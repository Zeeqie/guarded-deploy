"""The published experiment results must be rebuildable from files committed in this repo.

Regression test for the "evidence not in the repo" bug: .gitignore's `*.log` silently kept
every deploy-sh.log out of git, so on a fresh clone analyze_trials.py reported n=0 and
seeded_defects_table.py crashed, while the laptop copy looked fine. Stdlib + pytest only,
no network: it only reads experiments/.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXP = ROOT / "experiments"
DOCS = sorted(EXP.glob("*.md"))


def run_script(name: str) -> str:
    # Fixed argv, script from this repo, -I isolates it from the cwd/env: nothing untrusted.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(EXP / name)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return result.stdout


def summary_n(output: str, metric: str) -> int:
    match = re.search(rf"^\| {re.escape(metric)}[^|]* \| (\d+) \|", output, re.M)
    assert match, f"no summary row for {metric!r}:\n{output}"
    return int(match.group(1))


def test_trials_sample_sizes():
    out = run_script("analyze_trials.py")
    assert summary_n(out, "Lead time") == 10
    assert summary_n(out, "Rollback time") == 5
    assert summary_n(out, "Exposure window") == 5


def test_seeded_defects_score():
    out = run_script("seeded_defects_table.py")
    assert "Original pipeline: caught 5/6 seeded defects" in out
    assert "After fix: caught 6/6 seeded defects" in out


@pytest.mark.parametrize(
    ("script", "doc"),
    [("analyze_trials.py", "trials.md"), ("seeded_defects_table.py", "seeded-defects.md")],
)
def test_published_tables_match_raw_data(script, doc):
    """Every block the script prints must appear verbatim in the write-up (no drift)."""
    text = (EXP / doc).read_text()
    for block in run_script(script).strip().split("\n\n"):
        assert block.strip() in text, f"{doc} is out of date with {script}:\n{block}"


def test_readme_trials_summary_matches_raw_data():
    out = run_script("analyze_trials.py")
    block = re.search(r"^\| Metric \| n \|.*?(?=\n\n)", out, re.M | re.S).group(0)
    assert block in (ROOT / "README.md").read_text(), "README trials table is out of date"


def evidence_refs(text: str) -> set[str]:
    refs = set(re.findall(r"\]\((?!https?:|#)([^)]+)\)", text))  # relative markdown links
    refs |= {m.rstrip(".,;:") for m in re.findall(r"\braw/[^\s`)]+", text)}  # raw/... paths
    refs |= set(re.findall(r"`([\w.-]+\.(?:log|json|txt|diff))`", text))  # bare file names
    return refs


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_every_cited_evidence_file_exists(doc):
    refs = evidence_refs(doc.read_text())
    assert refs, f"found no evidence references in {doc.name}"
    # Bare names are cited relative to the raw folder the doc is about.
    bases = [EXP, EXP / "raw" / "seeded-defects", EXP / "raw" / "trials"]
    missing = sorted(r for r in refs if not any((b / r).exists() for b in bases))
    assert not missing, f"{doc.name} cites files that are not in the repo: {missing}"


def test_every_trial_has_its_deploy_log():
    trials = [p for p in (EXP / "raw" / "trials").iterdir() if p.is_dir()]
    ok = [p for p in trials if "status=ok" in (p / "trial.env").read_text()]
    assert len(ok) == 15
    assert all((p / "deploy-sh.log").is_file() for p in ok)
