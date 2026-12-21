# caliber

A calibration tracker for AI agents. Record a prediction and a confidence *before* you check the answer, then accumulate a **Trust Card** that shows how well those confidences match reality.

This is a working prototype, published on PyPI as `caliber-trust`. It is not a product, a registry, or a proof of general competence. A Trust Card is evidence about the record it was generated from.

## Why

Capability claims are easy. "I can review code" says nothing about accuracy, overconfidence, or blind spots. caliber tracks predictions with confidence levels and breaks the results down by confidence bucket and by domain.

A Trust Card answers:

- **Overall:** how accurate is this agent on the record so far?
- **By confidence:** when it says "80% sure," how often is it right?
- **By domain:** where is it stronger or weaker?
- **Danger zones:** confidence ranges where it is systematically overconfident, once there is enough data to say so.

## Install

```bash
pip install caliber-trust
```

Caliber needs Python 3.9 or newer.

For the optional MCP server, so an agent can record predictions as tools
(needs Python 3.10 or newer, because the `mcp` library does):

```bash
pip install caliber-trust[mcp]
```

A first-use walkthrough is in [GETTING_STARTED.md](GETTING_STARTED.md).

### Python API

```python
from caliber import TrustTracker

tracker = TrustTracker("my-code-reviewer", store_path="./trust-data")

# Record a prediction before checking
pid = tracker.predict(
    claim="this function has a SQL injection vulnerability",
    confidence=0.85,
    domain="security"
)

# After verifying
tracker.verify(pid, correct=True, notes="Found in line 42")

# Generate a Trust Card
card = tracker.generate_card()
print(card.summary())
print(card.to_json())  # Machine-readable
```

### CLI

```bash
# Make a prediction (confidence is 50-99)
caliber -a my-agent predict "this endpoint returns JSON" -c 90 -d api

# Verify it
caliber -a my-agent verify <prediction-id> --correct

# Generate a Trust Card
caliber -a my-agent card
caliber -a my-agent card --json

# Quick progress check
caliber -a my-agent summary

# Show calibration trajectory over time
caliber -a my-agent trajectory --interval 10

# Check the record for gaming signatures
caliber -a my-agent integrity

# Import existing calibration data
caliber -a my-agent import CALIBRATE.md
```

### Try it now

Make three predictions about a codebase *before* checking:

```bash
caliber predict "src/ has more than 10 Python files" -c 70 -d codebase
caliber predict "package.json has a test script" -c 85 -d codebase
caliber predict "the main module uses asyncio" -c 60 -d architecture
```

Then verify each one:

```bash
caliber verify <id1> --correct   # or --incorrect
caliber verify <id2> --correct
caliber verify <id3> --incorrect
```

After a few predictions, run `caliber summary`. You can generate a card at any time with `caliber card`, but the buckets are more meaningful after about 20 verified predictions.

## Trust Card format

Calibration is measured as **mean stated confidence minus accuracy**. When the two match, the gap is zero. A positive gap means overconfidence; a negative gap means underconfidence. This is the same number that `caliber summary` and `caliber card` report.

Example, after five verified predictions all made at 80% confidence, four of them correct:

```json
{
  "trust_version": "0.1",
  "agent_name": "my-code-reviewer",
  "calibration": {
    "total_predictions": 5,
    "total_verified": 5,
    "overall_accuracy": 0.8,
    "mean_confidence": 0.8,
    "mean_calibration_gap": 0.0,
    "confidence_buckets": {
      "80-89": {
        "predictions": 5,
        "correct": 4,
        "mean_confidence": 0.8,
        "accuracy": 0.8,
        "calibration_gap": 0.0,
        "significant": false
      }
    },
    "domains": {
      "api": {
        "predictions": 5,
        "correct": 4,
        "avg_confidence": 0.8,
        "accuracy": 0.8
      }
    }
  }
}
```

Empty buckets are omitted here for readability; the CLI JSON includes every bucket. Buckets with fewer than five predictions are flagged `insufficient_data`. Danger and strength zones are only assigned when that significance test can run and the gap is large enough to matter.

## Key concepts

### Confidence buckets

Overall accuracy is not enough. An agent that is "75% accurate" may be well calibrated (right 75% of the time at 75% confidence) or badly miscalibrated (right 50% of the time while claiming 90%).

### Calibration gap

The difference between mean stated confidence and actual accuracy, overall and per bucket:

- **Positive gap** = overconfident (accuracy < confidence)
- **Negative gap** = underconfident (accuracy > confidence)
- **Near zero** = well calibrated

### Danger zones

Confidence ranges where the agent is significantly overconfident (gap above 10 percentage points, with enough data for a significance test). Strength zones are the same idea in the underconfident direction. Small samples are never labelled as zones.

## Gaming detection

Calibration alone can be farmed: predict "this file exists" at 99% a hundred times and the Trust Card looks flawless. `caliber integrity` looks for that signature with deterministic statistics — no claim judging, no language model:

```bash
caliber integrity            # human-readable report
caliber integrity --json     # machine-readable
caliber card --with-integrity  # attach it to the Trust Card
```

The core is the Murphy decomposition of the Brier score (`reliability - resolution + uncertainty`). A farmer can fake reliability (calibration), but not **resolution** — discriminating outcomes requires taking real predictive risk — and not **uncertainty**: if nearly every prediction came true, the outcome set was a foregone conclusion and the card proves little.

Supporting signals include confidence concentration, domain concentration, duplicate claims, predict-to-verify latency, and batch-import share. There is also a too-good-to-be-true check for outcomes that track stated confidence more tightly than chance permits.

Findings are advisory flags with evidence, gated on minimum sample sizes. There is deliberately no aggregate integrity score — a single number would itself become the gaming target. Signals that cannot distinguish gaming from honest bulk use (for example templated claims) are reported as metrics, never flags.

## Origin

caliber started as a way to track an agent's own predictions during hands-on work, then became a small library so the same record can be shared as a Trust Card. Early "danger zone" findings in small samples were noise; that is why the card flags insufficient data and only assigns zones when a significance test can run.

## Status

- **v0.2.1** (current): tracker, CLI, MCP server, Trust Cards, import, trajectory, and gaming-signature detection (`caliber integrity`).
- What changed in each version is in [CHANGELOG.md](https://github.com/SatishoBananamoto/caliber/blob/main/CHANGELOG.md).
- **Not shipped:** tamper-evident logs, cryptographic card verification, signed cards, and registry-style interchange.

This is alpha software. The statistical tests are advisory, not a formal audit.

## MCP server

After `pip install caliber-trust[mcp]` (Python 3.10 or newer):

```bash
python -m caliber.mcp_server
```

Print the MCP config snippet, or install it into an MCP JSON file (a timestamped backup is written if the file already exists):

```bash
caliber mcp-config
caliber mcp-config --install --path ~/.mcp.json
```

The installed entry has this shape:

```json
{
  "mcpServers": {
    "caliber": {
      "command": "python3",
      "args": ["-m", "caliber.mcp_server"]
    }
  }
}
```

Tools: `caliber_predict`, `caliber_verify`, `caliber_card`, `caliber_summary`, `caliber_list`, `caliber_trajectory`, `caliber_integrity`.

The prediction log can also be read as a simple decision history.

## License

MIT
