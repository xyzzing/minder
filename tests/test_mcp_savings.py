"""Tests for mcp_savings module and its scorecard integration."""
import json

from minder_op import mcp_savings
from minder_op import scorecard

NOW = 1_790_003_600.0


def _valid_record(run_id="r1", ts=NOW, local_total=100, cert_est=50):
    return {
        "event": "windroos_mcp_certificate",
        "schema": "windroos.mcp-certificate/v1",
        "run_id": run_id,
        "task_id": "t1",
        "verdict": "PASS",
        "patch_digest": "abc",
        "result_digest": "def",
        "attempts": 1,
        "local_prompt_tokens": 60,
        "local_completion_tokens": 40,
        "local_total_tokens": local_total,
        "certificate_tokens_est": cert_est,
        "savings_ratio": 2.0,
        "advisory_risk_count": 0,
        "suppression_count": 0,
        "out_of_scope_count": 0,
        "ts": ts,
    }


def test_validate_accepts_complete_record():
    assert mcp_savings.validate_certificate_record(_valid_record()) == []


def test_validate_rejects_missing_keys():
    record = _valid_record()
    del record["run_id"]
    del record["verdict"]
    errors = mcp_savings.validate_certificate_record(record)
    assert any("run_id" in e for e in errors)
    assert any("verdict" in e for e in errors)


def test_validate_rejects_wrong_schema():
    record = _valid_record()
    record["schema"] = "wrong/v0"
    errors = mcp_savings.validate_certificate_record(record)
    assert any("schema" in e for e in errors)


def test_validate_rejects_invalid_verdict():
    record = _valid_record()
    record["verdict"] = "MAYBE"
    errors = mcp_savings.validate_certificate_record(record)
    assert any("verdict" in e for e in errors)


def test_validate_rejects_zero_certificate_tokens():
    record = _valid_record()
    record["certificate_tokens_est"] = 0
    errors = mcp_savings.validate_certificate_record(record)
    assert any("certificate_tokens_est" in e for e in errors)


def test_validate_rejects_bool_values():
    record = _valid_record()
    record["attempts"] = True
    errors = mcp_savings.validate_certificate_record(record)
    assert any("attempts" in e for e in errors)


def test_summarize_records_empty():
    result = mcp_savings.summarize_records([])
    assert result["frontier_savings_ratio"] is None
    assert result["runs"] == 0


def test_summarize_records_counts_and_ratio():
    r1 = _valid_record(run_id="a", local_total=100, cert_est=25)
    r2 = _valid_record(run_id="b", local_total=200, cert_est=50)
    bad = _valid_record(run_id="c")
    bad["schema"] = "bad"
    unrelated = {"event": "something_else", "ts": NOW}
    result = mcp_savings.summarize_records([r1, r2, bad, unrelated])
    assert result["runs"] == 2
    assert result["invalid_records"] == 1
    assert result["local_tokens_total"] == 300
    assert result["certificate_tokens_total"] == 75
    assert result["frontier_savings_ratio"] == 4.0


def test_summarize_records_since_filter():
    old = _valid_record(run_id="old", ts=NOW - 7200)
    new = _valid_record(run_id="new", ts=NOW)
    result = mcp_savings.summarize_records(
        [old, new], since=NOW - 3600)
    assert result["runs"] == 1
    assert result["local_tokens_total"] == 100


def test_summarize_file_missing(tmp_path):
    path = tmp_path / "nonexistent.jsonl"
    result = mcp_savings.summarize_file(path)
    assert result["runs"] == 0
    assert result["frontier_savings_ratio"] is None


def test_summarize_file_skips_malformed(tmp_path):
    path = tmp_path / "events.jsonl"
    valid = _valid_record()
    path.write_text(
        "not json at all\n"
        + json.dumps(valid) + "\n"
    )
    result = mcp_savings.summarize_file(path)
    assert result["runs"] == 1
    assert result["local_tokens_total"] == 100


def _setup_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MINDER_DSH_HOME", str(tmp_path / "dsh"))
    monkeypatch.setenv("MINDER_STATE_DIR", str(tmp_path / "state"))
    (tmp_path / "state").mkdir(parents=True, exist_ok=True)


def test_scorecard_frontier_savings_empty(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)
    report = scorecard.build(
        tmp_path / "m.sqlite", now=NOW,
        events_path=tmp_path / "state" / "events.jsonl")
    text = scorecard.render_text(report)
    assert "frontier savings    n/a" in text
    assert set(report["scores"]) == {
        "capture", "cost", "failures", "learning", "context", "hygiene"}


def test_scorecard_frontier_savings_populated(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)
    ev_path = tmp_path / "state" / "events.jsonl"
    rec = _valid_record(local_total=200, cert_est=50)
    ev_path.write_text(json.dumps(rec) + "\n")
    report = scorecard.build(
        tmp_path / "m.sqlite", now=NOW, events_path=ev_path)
    fs = report["scores"]["cost"]["frontier_savings"]
    assert fs["runs"] == 1
    assert fs["frontier_savings_ratio"] == 4.0
    text = scorecard.render_text(report)
    assert "frontier savings" in text
    assert "4.0x" in text
    assert set(report["scores"]) == {
        "capture", "cost", "failures", "learning", "context", "hygiene"}
