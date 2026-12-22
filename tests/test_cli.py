"""Tests for caliber CLI commands."""

import json
from importlib.metadata import version

from click.testing import CliRunner

from caliber import __version__
from caliber.cli import cli


def _record_verified_predictions(runner: CliRunner, store: str, count: int) -> None:
    """Create and verify predictions through the CLI."""
    for i in range(count):
        pid = f"cli-{i}"
        result = runner.invoke(
            cli,
            [
                "--agent",
                "cli-test",
                "--store",
                store,
                "predict",
                f"claim {i}",
                "--confidence",
                "80",
                "--domain",
                "codebase",
                "--id",
                pid,
            ],
        )
        assert result.exit_code == 0

        result = runner.invoke(
            cli,
            [
                "--agent",
                "cli-test",
                "--store",
                store,
                "verify",
                pid,
                "--correct",
            ],
        )
        assert result.exit_code == 0


def test_trajectory_command_reports_insufficient_data(tmp_path):
    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--agent",
            "cli-test",
            "--store",
            str(tmp_path),
            "trajectory",
            "--interval",
            "5",
        ],
    )

    assert result.exit_code == 0
    assert "Need at least 5 verified predictions" in result.output


def test_trajectory_command_shows_summary(tmp_path):
    runner = CliRunner()
    _record_verified_predictions(runner, str(tmp_path), count=5)

    result = runner.invoke(
        cli,
        [
            "--agent",
            "cli-test",
            "--store",
            str(tmp_path),
            "trajectory",
            "--interval",
            "5",
        ],
    )

    assert result.exit_code == 0
    assert "Trajectory: cli-test" in result.output
    assert "Snapshots: 1" in result.output


def test_cli_multi_agent_workflow_keeps_cards_separate(tmp_path):
    runner = CliRunner()
    store = str(tmp_path)

    alpha_predict = runner.invoke(
        cli,
        [
            "--agent",
            "agent alpha",
            "--store",
            store,
            "predict",
            "alpha prediction",
            "--confidence",
            "80",
            "--domain",
            "codebase",
            "--id",
            "alpha-1",
        ],
    )
    assert alpha_predict.exit_code == 0

    beta_predict = runner.invoke(
        cli,
        [
            "--agent",
            "agent/alpha",
            "--store",
            store,
            "predict",
            "beta prediction",
            "--confidence",
            "70",
            "--domain",
            "design",
            "--id",
            "beta-1",
        ],
    )
    assert beta_predict.exit_code == 0

    alpha_verify = runner.invoke(
        cli,
        ["--agent", "agent alpha", "--store", store, "verify", "alpha-1", "--correct"],
    )
    assert alpha_verify.exit_code == 0

    beta_verify = runner.invoke(
        cli,
        ["--agent", "agent/alpha", "--store", store, "verify", "beta-1", "--incorrect"],
    )
    assert beta_verify.exit_code == 0

    alpha_card = runner.invoke(
        cli,
        ["--agent", "agent alpha", "--store", store, "card", "--json"],
    )
    beta_card = runner.invoke(
        cli,
        ["--agent", "agent/alpha", "--store", store, "card", "--json"],
    )

    assert alpha_card.exit_code == 0
    assert beta_card.exit_code == 0

    alpha = json.loads(alpha_card.output)
    beta = json.loads(beta_card.output)

    assert alpha["agent_name"] == "agent alpha"
    assert alpha["calibration"]["overall_accuracy"] == 1.0
    assert alpha["calibration"]["domains"] == {
        "codebase": {
            "predictions": 1,
            "correct": 1,
            "avg_confidence": 0.8,
            "accuracy": 1.0,
        }
    }

    assert beta["agent_name"] == "agent/alpha"
    assert beta["calibration"]["overall_accuracy"] == 0.0
    assert beta["calibration"]["domains"] == {
        "design": {
            "predictions": 1,
            "correct": 0,
            "avg_confidence": 0.7,
            "accuracy": 0.0,
        }
    }

    assert (tmp_path / "agent%20alpha.json").exists()
    assert (tmp_path / "agent%2Falpha.json").exists()


def test_import_command_imports_calibrate_md(tmp_path):
    runner = CliRunner()
    source = tmp_path / "CALIBRATE.md"
    source.write_text(
        """\
# CALIBRATE.md

### [P-001] 2026-03-24 — codebase

**Prediction:** Project has fewer than 15 files.
**Confidence:** 75%
**Actual:** 10 files.
**Result:** correct
"""
    )

    result = runner.invoke(
        cli,
        [
            "--agent",
            "import-agent",
            "--store",
            str(tmp_path),
            "import",
            str(source),
        ],
    )

    assert result.exit_code == 0
    assert "Imported 1 predictions" in result.output

    card = runner.invoke(
        cli,
        ["--agent", "import-agent", "--store", str(tmp_path), "card", "--json"],
    )
    assert card.exit_code == 0
    data = json.loads(card.output)
    assert data["agent_name"] == "import-agent"
    assert data["calibration"]["total_verified"] == 1


def test_mcp_config_prints_json(tmp_path):
    runner = CliRunner()

    result = runner.invoke(
        cli,
        [
            "mcp-config",
            "--cwd",
            str(tmp_path),
            "--python",
            "python3.12",
        ],
    )

    assert result.exit_code == 0
    data = json.loads(result.output)
    config = data["mcpServers"]["caliber"]
    assert config["command"] == "python3.12"
    assert config["args"] == ["-m", "caliber.mcp_server"]
    assert config["cwd"] == str(tmp_path)


def test_mcp_config_install_merges_existing_config_and_keeps_backup(tmp_path):
    runner = CliRunner()
    config_path = tmp_path / ".mcp.json"
    config_path.write_text(json.dumps({
        "mcpServers": {
            "other": {
                "command": "node",
                "args": ["server.js"],
            }
        }
    }) + "\n")

    result = runner.invoke(
        cli,
        [
            "mcp-config",
            "--install",
            "--path",
            str(config_path),
            "--cwd",
            str(tmp_path),
        ],
    )

    assert result.exit_code == 0
    data = json.loads(config_path.read_text())
    assert data["mcpServers"]["other"]["command"] == "node"
    assert data["mcpServers"]["caliber"] == {
        "command": "python3",
        "args": ["-m", "caliber.mcp_server"],
        "cwd": str(tmp_path),
    }
    assert list(tmp_path.glob(".mcp.json.*.bak"))


def test_integrity_command_insufficient_data(tmp_path):
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--agent", "cli-test", "--store", str(tmp_path), "integrity"],
    )
    assert result.exit_code == 0
    assert "nothing to analyze" in result.output


def test_integrity_command_flags_farming(tmp_path):
    runner = CliRunner()
    _record_verified_predictions(runner, str(tmp_path), 25)

    result = runner.invoke(
        cli,
        ["--agent", "cli-test", "--store", str(tmp_path), "integrity"],
    )
    assert result.exit_code == 0
    assert "Integrity Report: cli-test" in result.output
    # All-correct single-domain instant-verified record must be flagged
    assert "LOW_OUTCOME_VARIANCE" in result.output
    assert "DOMAIN_CONCENTRATION" in result.output
    assert "INSTANT_VERIFICATION" in result.output


def test_integrity_command_json(tmp_path):
    runner = CliRunner()
    _record_verified_predictions(runner, str(tmp_path), 25)

    result = runner.invoke(
        cli,
        ["--agent", "cli-test", "--store", str(tmp_path), "integrity", "--json"],
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["agent_name"] == "cli-test"
    assert data["n_verified"] == 25
    codes = [f["code"] for f in data["flags"]]
    assert "LOW_OUTCOME_VARIANCE" in codes
    assert "metrics" in data


def test_card_with_integrity(tmp_path):
    runner = CliRunner()
    _record_verified_predictions(runner, str(tmp_path), 25)

    result = runner.invoke(
        cli,
        ["--agent", "cli-test", "--store", str(tmp_path),
         "card", "--with-integrity", "--json"],
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "calibration" in data
    assert "integrity" in data
    assert data["integrity"]["n_verified"] == 25
    assert data["integrity"]["flags"]

    text = runner.invoke(
        cli,
        ["--agent", "cli-test", "--store", str(tmp_path),
         "card", "--with-integrity"],
    )
    assert text.exit_code == 0
    assert "Trust Card: cli-test" in text.output
    assert "Integrity Report: cli-test" in text.output


def test_card_without_integrity_unchanged(tmp_path):
    runner = CliRunner()
    _record_verified_predictions(runner, str(tmp_path), 25)

    result = runner.invoke(
        cli,
        ["--agent", "cli-test", "--store", str(tmp_path), "card", "--json"],
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "integrity" not in data


def test_version_option():
    runner = CliRunner()
    result = runner.invoke(cli, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output
    assert "Traceback" not in result.output


def test_version_matches_the_installed_package():
    """pyproject.toml and caliber.__version__ are bumped together."""
    assert version("caliber-trust") == __version__


def test_predict_rejects_low_confidence_cleanly(tmp_path):
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--agent", "t", "--store", str(tmp_path),
         "predict", "claim", "--confidence", "40", "--domain", "x"],
    )
    assert result.exit_code != 0
    assert "Traceback" not in result.output
    assert "0.50" in result.output or "50" in result.output


def test_predict_rejects_100_percent_cleanly(tmp_path):
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["--agent", "t", "--store", str(tmp_path),
         "predict", "claim", "--confidence", "100", "--domain", "x"],
    )
    assert result.exit_code != 0
    assert "Traceback" not in result.output
    assert "0.99" in result.output or "99" in result.output


def test_card_and_summary_agree_on_calibration_gap(tmp_path):
    runner = CliRunner()
    store = str(tmp_path)
    predict = runner.invoke(
        cli,
        ["--agent", "t", "--store", store,
         "predict", "this endpoint returns JSON", "-c", "90", "-d", "api",
         "--id", "p1"],
    )
    assert predict.exit_code == 0
    verify = runner.invoke(
        cli,
        ["--agent", "t", "--store", store, "verify", "p1", "--correct"],
    )
    assert verify.exit_code == 0

    summary = runner.invoke(cli, ["--agent", "t", "--store", store, "summary"])
    card_json = runner.invoke(
        cli, ["--agent", "t", "--store", store, "card", "--json"]
    )
    card_text = runner.invoke(cli, ["--agent", "t", "--store", store, "card"])
    assert summary.exit_code == 0
    assert card_json.exit_code == 0
    assert card_text.exit_code == 0

    data = json.loads(card_json.output)
    gap = data["calibration"]["mean_calibration_gap"]
    assert abs(gap - (0.90 - 1.0)) < 1e-9
    # Both commands use the same wording helper: "10.0% (underconfident)"
    assert "10.0% (underconfident)" in summary.output
    assert "10.0% (underconfident)" in card_text.output
    bucket = data["calibration"]["confidence_buckets"]["90-99"]
    assert bucket["mean_confidence"] == 0.9
    assert abs(bucket["calibration_gap"] - (0.90 - 1.0)) < 1e-9


def test_mcp_config_omits_cwd_by_default():
    runner = CliRunner()
    result = runner.invoke(cli, ["mcp-config"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    config = data["mcpServers"]["caliber"]
    assert config["command"] == "python3"
    assert config["args"] == ["-m", "caliber.mcp_server"]
    assert "cwd" not in config


def test_badge_url_is_safely_encoded(tmp_path):
    runner = CliRunner()
    store = str(tmp_path)
    runner.invoke(
        cli,
        ["--agent", "t", "--store", store, "predict", "claim",
         "-c", "80", "-d", "api", "--id", "p1"],
    )
    runner.invoke(cli, ["--agent", "t", "--store", store, "verify", "p1", "--correct"])
    result = runner.invoke(cli, ["--agent", "t", "--store", store, "badge"])
    assert result.exit_code == 0
    assert "Traceback" not in result.output
    url_line = next(line for line in result.output.splitlines() if line.startswith("Badge URL:"))
    url = url_line.split(" ", 2)[2]
    assert url.startswith("https://img.shields.io/")
    assert " " not in url
    assert "%%" not in url


def test_verify_already_verified_is_clean_error(tmp_path):
    runner = CliRunner()
    store = str(tmp_path)
    runner.invoke(
        cli,
        ["--agent", "t", "--store", store, "predict", "claim",
         "-c", "80", "-d", "api", "--id", "p1"],
    )
    first = runner.invoke(cli, ["--agent", "t", "--store", store, "verify", "p1", "--correct"])
    assert first.exit_code == 0
    second = runner.invoke(cli, ["--agent", "t", "--store", store, "verify", "p1", "--incorrect"])
    assert second.exit_code != 0
    assert "Traceback" not in second.output
    assert "already verified" in second.output


def test_predict_duplicate_id_is_clean_error(tmp_path):
    runner = CliRunner()
    store = str(tmp_path)
    first = runner.invoke(
        cli,
        ["--agent", "t", "--store", store, "predict", "one",
         "-c", "80", "-d", "api", "--id", "dup"],
    )
    assert first.exit_code == 0
    second = runner.invoke(
        cli,
        ["--agent", "t", "--store", store, "predict", "two",
         "-c", "80", "-d", "api", "--id", "dup"],
    )
    assert second.exit_code != 0
    assert "Traceback" not in second.output
    assert "already exists" in second.output


def test_import_command_reports_csv_rows_without_a_result(tmp_path):
    source = tmp_path / "data.csv"
    source.write_text("claim,confidence,domain,correct\na,80,x,yes\nb,80,x,\n")

    result = CliRunner().invoke(
        cli, ["--agent", "a", "--store", str(tmp_path), "import", str(source)]
    )

    assert result.exit_code == 0
    assert "Imported 1 predictions" in result.output
    assert "1 CSV row has no result" in result.output
    assert "row 3" in result.output
