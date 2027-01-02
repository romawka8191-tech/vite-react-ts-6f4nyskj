# quantbet — pricing soccer 1X2 markets with a calibrated deep model

![CI](https://github.com/aykan2004/quantbet/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

QuantBet records paper forecasts for regulation-time home wins, draws and away wins.
The season service reads an existing QuantData projection. It stores decisions,
prices, settlement evidence and calibration trials in SQLite. No command places a wager.

**The market still scored better.** On 28 chronological odds-test fixtures the
model had log loss 1.0624 against 0.9401 for the normalized market. The old
file-order comparison mixed time periods.

> **[Read the full statistical analysis](docs/RESEARCH_NOTE.md)**
> The research note covers the original 18.3% paper loss, the calibration
> findings and the corrected evaluation on 853 matches.

## Project video

https://github.com/user-attachments/assets/631724bc-a974-4d8b-87cc-581e9e94b98b

[Download the QuantBet and QuantData explainer (MP4, 2:02, 8.4 MB)](https://github.com/aykan2004/quantbet/blob/main/docs/media/QuantBet-and-QuantData.mp4?raw=1)

## Reproduce the offline checks

Use a checkout on Linux or macOS with Python 3.11 or newer. The legacy ledger uses POSIX locks.
The data and models live next to the source tree, so use an editable installation.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest
ruff check quantbet tests analysis
python -m quantbet.release
python -m analysis.make_research_note --output validation-local.json
```

The comparison runs three neural variants, a regularized Poisson baseline, an odds
simulation and log-day resampling of the legacy ledger. It uses temporary model
files and requires a new output path. The output records the seed, software
version and input hashes. Small numerical differences are possible across platforms.

## Season policy v3

- The primary runtime stays frozen. Each team must have training observations in
  the [checkpoint support table](models/frozen-support.json). Unknown and zero-count
  teams get separate pass reasons. Reproduce the counts with `python -m quantbet.support`.
- A recorded Pinnacle H/D/A observation must match the event and competition.
  Early decisions occur 24 to 48 hours before the scheduled kickoff. An observation
  may be at most 10 minutes old when available and 15 minutes old at source.
- Form uses up to five same-competition regulation results per side with a
  24-hour lag. At least one result per side is required. Each selection needs
  probability ≥25%, model EV ≥15% and decimal odds from 1.20 through 8.
  The highest eligible EV wins. Quarter Kelly is capped at 2.5% of available units
  and rounded down to cents. Every open stake stays reserved.
- Decisions retain per-outcome rejections, team support, release digest, model
  versions and the balance before sizing. A separate balance journal records
  reservations. Only one decision per fixture can be served across policy versions.
- A current matched check, a single consistent evaluation and a matching proof
  are required for settlement. Withdrawal or conflicting evidence triggers review.
  The original close is retained separately when the kickoff clock changes.
- The EPL shadow and its Poisson comparison cannot select a pick. A calibration
  trial uses later data and needs explicit approval. See [operations](deploy/azure/README.md).

Run `python -m quantbet.replay BASELINE` with the baseline snapshot pinned in
[replay.py](quantbet/replay.py). To compare a later snapshot, add
`--snapshot FILE --sha256 DIGEST` using the dashboard snapshot ID. Replay checks
decisions and stakes against recorded probabilities and available funds, then
validates results against their proofs. Snapshots stay outside the repository.

## Other entry points

| Command | Effect |
|---|---|
| `python -m quantbet train` | Write an isolated timestamped candidate under models |
| `python -m quantbet baseline` | Evaluate regularized Poisson on the same match holdout |
| `python -m quantbet backtest` | Run the small historical odds demonstration and save a curve |
| `python -m quantbet report` | Read the older JSON ledger and separate 1X2 calibration |
| `python -m quantbet slip --profile safe --no-input` | Scan future fixtures without logging picks |
| `python -m quantbet settle` | Grade existing pending JSON entries |
| `python -m quantbet build-dataset` | Spend historical API credits and write a new data version |

The last three commands require provider credentials. Set them using `.env.example`.
The interactive slip requires exact event and kickoff agreement and a fresh, complete
quote. It remains separate from the shared season feed. Legacy cron runs settlement
only. The old incremental weight update is disabled.

See [data provenance](data/README.md) and the [MIT license](LICENSE).
