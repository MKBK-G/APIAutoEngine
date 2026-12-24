import os

import pytest

from core.yaml_runner import load_case, run_case, discover_cases

CASE_DIR = os.path.join(os.path.dirname(__file__), "testcases")
CASE_FILES = discover_cases(CASE_DIR)


@pytest.mark.parametrize(
    "case_file",
    CASE_FILES,
    ids=[os.path.splitext(os.path.basename(f))[0] for f in CASE_FILES],
)
def test_yaml_case(kw, case_file):
    case = load_case(case_file)
    run_case(kw, case)