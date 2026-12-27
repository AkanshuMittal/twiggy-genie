"""The evaluation runner end to end, with a scripted model and the real server."""

import json

from evals.run_evals import main
from tests.integration.test_genie_agent import ScriptedModel, server  # noqa: F401 (fixture)


def test_runner_writes_reports_and_resumes(server, tmp_path):  # noqa: F811
    model = ScriptedModel()
    model.script = ["What would you like to eat?"]
    base = ["--url", server, "--out", str(tmp_path)]
    assert main([*base, "--only", "4"], llm=model) == 0  # "something nice"

    [report] = tmp_path.glob("*/report.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["summary"]["passed"] == 1 and data["summary"]["cost_usd"] is None
    assert data["meta"]["dataset_sha256"] and report.with_name("report.csv").exists()

    # A second run keeps that result, adds intent 11 and overwrites nothing.
    model.script = ["Two of what?"]
    assert main([*base, "--only", "4,11", "--resume", str(report)], llm=model) == 0
    assert len(list(tmp_path.glob("*/report.json"))) == 2


def test_a_model_error_is_not_counted_as_a_failure(server, tmp_path):  # noqa: F811
    class Limited(Exception):
        status_code = 429

    model = ScriptedModel()
    model.script = [Limited()]
    assert main(["--url", server, "--out", str(tmp_path), "--only", "4"], llm=model) == 2
    [report] = tmp_path.glob("*/report.json")
    summary = json.loads(report.read_text(encoding="utf-8"))["summary"]
    assert summary["errors"] == 1 and summary["failed"] == 0 and summary["not_run"] == [4]