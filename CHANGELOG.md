# Changelog

## 0.2.2

### Results that can change

- CSV results written as `y` or `1.0` are imported as correct. They were
  imported as incorrect.
- CSV rows with an empty result are skipped, and the import lists them. They
  were imported as incorrect without a warning.

If you imported a CSV with 0.2.1 or earlier, check it for these values.

### Now refused

- CSV results that are not a recognised word, such as a typo. They were
  imported as incorrect.
- A CSV with any bad row is refused as a whole. The rows before the bad one
  used to be recorded, so importing the corrected file recorded them twice.

### Documentation

- The MCP server needs Python 3.10 or newer. Python 3.9 and 3.10 are now tested.

## 0.2.1

This release brings the PyPI package in line with the code and documentation
on GitHub. Most of these changes have been in the GitHub code since 20 November
2026, but it was still labelled 0.2.0. The 0.2.0 package on PyPI, built on
10 June 2026, has none of them.

### Results that can change

Existing prediction files load without conversion. The same data can produce a
different Trust Card:

- **Calibration gap** is now mean stated confidence minus accuracy. It used the
  midpoint of each confidence bucket, so an agent that was right exactly 90% of
  the time at 90% confidence was reported as 4.5 points overconfident.
- **Danger and strength zones** need at least 5 verified predictions and a
  significant gap. They could be assigned from 3.
- **Confidence buckets** count in-between values such as 59.5%. These were left
  out of every bucket.

### Now refused

- Verifying a prediction that already has an outcome. The new outcome used to
  replace the old one without a warning.
- Reusing a prediction ID. The new prediction used to replace the old one.
  Importing the same `CALIBRATE.md` again still works: identical entries are
  skipped, and an entry that differs from the recorded one is an error.
- Empty claims, domains and agent names, and agent names containing a null byte.
- CSV rows without a claim or a domain.

### Fixed

- Prediction files are written to a temporary file and then swapped in, so an
  interrupted save no longer leaves a half-written record.
- The command line and the MCP tools report bad input as a short error message.
  CSV errors name the missing columns or the row.
- `caliber badge` encodes its URL correctly.
- `caliber mcp-config` no longer adds the current directory to the config unless
  you pass `--cwd`.
- Importing the MCP server module no longer creates `~/.caliber`.

### Added

- `caliber --version`.
- `mean_confidence` for each bucket in the Trust Card JSON.

### Documentation

- The commitment hash is described as what it is: a salted hash that can be
  checked if you published it beforehand. It does not by itself prove when a
  prediction was made.
- The `mcp` extra now requires `mcp` below version 2.

## 0.2.0

Released on PyPI on 10 June 2026. Added `caliber integrity`, which looks for
signs that a prediction record was gamed.

## 0.1.0

Released on PyPI on 26 March 2026. First release.
