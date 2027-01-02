"""Train the outcome model from scratch on the historical match CSV.

Methodology notes (the details that make results trustworthy):
- Chronological split (train -> stop -> calibrate -> test). A random split lets the model
  "predict" matches using information from later matches by the same teams.
- The feature scaler is fit on the *training* slice only. Fitting it on the
  full dataset (the original implementation) leaks test-set statistics.
- Early stopping on validation log-loss, not accuracy: we bet on
  probabilities, so probability quality is the objective.
- Temperature scaling fit on a separate calibration set. An uncalibrated softmax
  destroys a betting strategy even when accuracy is fine — EV thresholds
  compare model probabilities directly against market prices.
"""

import argparse
import copy
import logging
import random
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader, TensorDataset

from .config import MODEL_FILE, TRAINING_CSV
from .epl import features
from .features import GD_CLIP
from .model import Mappings, SuperSoccerNet
from .support import training_support

log = logging.getLogger(__name__)

SEED = 42
MAX_EPOCHS = 200
PATIENCE = 15
BATCH_SIZE = 128
LR = 5e-4
WEIGHT_DECAY = 1e-5
CONT_COLS = ["home_form", "away_form", "home_gd", "away_gd"]


def set_seed(seed: int = SEED) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def load_training_frame(csv_path=TRAINING_CSV) -> pd.DataFrame:
    df = pd.read_csv(csv_path, encoding="utf-8")
    df["date"] = pd.to_datetime(df["date"], utc=True)
    df = df.sort_values("date").reset_index(drop=True)

    if (
        df[["date", "league_id", "home_team", "away_team", "home_goals", "away_goals", "result"]]
        .isna()
        .any()
        .any()
    ):
        raise ValueError("Incomplete match record")
    if df.duplicated(["league_id", "date", "home_team", "away_team"]).any():
        raise ValueError("Repeated match")
    history = defaultdict(list)
    inputs = []
    for r in df.itertuples():
        if r.result != (
            0 if r.home_goals > r.away_goals else 2 if r.home_goals < r.away_goals else 1
        ):
            raise ValueError("Score and label disagree")
        games = history[r.league_id]
        at = r.date.to_pydatetime() - timedelta(hours=36)
        inputs.append(features(games, r.home_team, r.away_team, at))
        games.append((r.date.to_pydatetime(), r.home_team, r.away_team, r.home_goals, r.away_goals))
    df["seq_data"] = [x["seq"] for x in inputs]
    df[CONT_COLS] = np.array([x["raw"] for x in inputs])
    df[["home_importance", "away_importance"]] = 0.5
    df = df.loc[[bool(f["home_history"] and f["away_history"]) for f in inputs]].reset_index(
        drop=True
    )

    df["home_gd"] = df["home_gd"].clip(-GD_CLIP, GD_CLIP)
    df["away_gd"] = df["away_gd"].clip(-GD_CLIP, GD_CLIP)
    return df


def time_splits(df):
    """Keep kickoff ties together. A label must be known before the next decision."""
    cutoffs = [df.date.iloc[int(len(df) * p)] for p in (0.65, 0.725, 0.80)]
    parts = []
    start = df.date.min()
    for end in cutoffs:
        parts.append(df[(df.date >= start) & (df.date + timedelta(hours=60) < end)])
        start = end
    parts.append(df[df.date >= start])
    if any(len(part) < 2 or part.result.nunique() != 3 for part in parts):
        raise ValueError("Insufficient classes or dates for four chronological partitions")
    return parts


def build_vocabs(df: pd.DataFrame) -> tuple[dict[str, int], dict[int, int]]:
    teams = sorted(pd.concat([df["home_team"], df["away_team"]]).unique())
    team_vocab = {t: i for i, t in enumerate(["<UNK>", *teams])}
    league_vocab = {int(league): i for i, league in enumerate(sorted(df["league_id"].unique()))}
    return team_vocab, league_vocab


def _tensors(df: pd.DataFrame, mean: np.ndarray, scale: np.ndarray) -> TensorDataset:
    cats = torch.tensor(df[["h_idx", "a_idx", "l_idx"]].values, dtype=torch.long)
    scaled = (df[CONT_COLS].values - mean) / scale
    cont = torch.FloatTensor(np.hstack([scaled, df[["home_importance", "away_importance"]].values]))
    seqs = torch.FloatTensor(np.array(df["seq_data"].tolist()))
    labels = torch.tensor(df["result"].values, dtype=torch.long)
    return TensorDataset(cats, seqs, cont, labels)


@torch.no_grad()
def collect_logits(net: SuperSoccerNet, loader: DataLoader) -> tuple[torch.Tensor, torch.Tensor]:
    net.eval()
    logits, labels = [], []
    for cats, seqs, cont, y in loader:
        logits.append(net(cats[:, 0], cats[:, 1], cats[:, 2], seqs, cont))
        labels.append(y)
    return torch.cat(logits), torch.cat(labels)


def fit_temperature(logits: torch.Tensor, labels: torch.Tensor) -> float:
    """Post-hoc calibration (Guo et al. 2017): one scalar T minimizing val NLL."""
    # Cross-entropy is convex in inverse temperature. Shrink toward the
    # identity with a unit quadratic penalty and keep the search finite.
    z = logits.detach().double().numpy()
    y = labels.detach().numpy()
    if not len(z) or not np.isfinite(z).all():
        raise ValueError("Calibration requires finite logits")
    z = z - z.max(1, keepdims=True)
    low, high = 0.25, 4.0
    for _ in range(48):
        beta = (low + high) / 2
        ex = np.exp(z * beta)
        derivative = ((ex * z).sum(1) / ex.sum(1) - z[np.arange(len(z)), y]).sum() + beta - 1
        if derivative > 0:
            high = beta
        else:
            low = beta
    return 2 / (low + high)


def evaluate(logits: torch.Tensor, labels: torch.Tensor, temperature: float = 1.0) -> dict:
    probs = torch.softmax(logits / temperature, dim=1)
    n = len(labels)
    onehot = torch.zeros_like(probs).scatter_(1, labels.unsqueeze(1), 1.0)
    return {
        "n": n,
        "accuracy": (probs.argmax(dim=1) == labels).float().mean().item(),
        "log_loss": nn.functional.nll_loss(torch.log(probs.clamp_min(1e-12)), labels).item(),
        "brier": ((probs - onehot) ** 2).sum(dim=1).mean().item(),
    }


def train(csv_path=TRAINING_CSV, model_path=None, mappings_path=None, variant="full") -> dict:
    if variant not in {"full", "no_sequence", "form_only"}:
        raise ValueError("Unknown training variant")
    if model_path is None and mappings_path is None:
        out = Path(MODEL_FILE).parent / datetime.now(UTC).strftime("candidate-%Y%m%dT%H%M%S%fZ")
        out.mkdir()
        model_path, mappings_path = out / "weights.pth", out / "mappings.json"
    if (
        model_path is None
        or mappings_path is None
        or Path(model_path).resolve() == Path(mappings_path).resolve()
    ):
        raise ValueError("Choose distinct new paths for both artifacts")
    if any(Path(p).exists() for p in (model_path, mappings_path)):
        raise FileExistsError("Model bundles are immutable")
    set_seed()
    df = load_training_frame(csv_path)
    first = time_splits(df)[0]
    team_vocab, league_vocab = build_vocabs(first)
    support = training_support(first.to_dict("records"), team_vocab)
    for name, side in [("h_idx", "home_team"), ("a_idx", "away_team")]:
        df[name] = df[side].map(team_vocab).fillna(0).astype(int)
    if variant != "full":
        df["seq_data"] = [[[0, 0, 0, 0]] * 5 for _ in range(len(df))]
    if variant == "form_only":
        df[["h_idx", "a_idx"]] = 0
    df["l_idx"] = df.league_id.map(league_vocab)
    if df.l_idx.isna().any():
        raise ValueError("Unsupported competition outside fit window")
    train_df, val_df, cal_df, test_df = time_splits(df)

    # Scaler statistics come from the training slice only.
    mean = train_df[CONT_COLS].values.mean(axis=0)
    scale = train_df[CONT_COLS].values.std(axis=0)
    scale[scale == 0] = 1.0

    train_loader = DataLoader(_tensors(train_df, mean, scale), batch_size=BATCH_SIZE, shuffle=True)
    val_loader = DataLoader(_tensors(val_df, mean, scale), batch_size=512)
    cal_loader = DataLoader(_tensors(cal_df, mean, scale), batch_size=512)
    test_loader = DataLoader(_tensors(test_df, mean, scale), batch_size=512)

    net = SuperSoccerNet(len(team_vocab), len(league_vocab))
    opt = optim.Adam(net.parameters(), lr=LR, weight_decay=WEIGHT_DECAY)
    loss_fn = nn.CrossEntropyLoss()

    best_val, best_state, since_best = float("inf"), None, 0
    print(f"Training on {len(train_df)} matches (val {len(val_df)}, test {len(test_df)})...")

    for epoch in range(MAX_EPOCHS):
        net.train()
        for cats, seqs, cont, y in train_loader:
            if len(y) < 2:
                continue
            cats[:, :2] = cats[:, :2].masked_fill(torch.rand(cats[:, :2].shape) < 0.08, 0)
            opt.zero_grad()
            loss = loss_fn(net(cats[:, 0], cats[:, 1], cats[:, 2], seqs, cont), y)
            loss.backward()
            opt.step()

        val_logits, val_labels = collect_logits(net, val_loader)
        val_loss = loss_fn(val_logits, val_labels).item()
        if val_loss < best_val - 1e-4:
            best_val, best_state, since_best = val_loss, copy.deepcopy(net.state_dict()), 0
        else:
            since_best += 1
        if epoch % 10 == 0 or since_best == 0:
            log.info(
                "epoch %03d | val log-loss %.4f%s", epoch, val_loss, " *" if since_best == 0 else ""
            )
        if since_best >= PATIENCE:
            print(f"Early stopping at epoch {epoch} (best val log-loss {best_val:.4f}).")
            break

    net.load_state_dict(best_state)

    val_logits, val_labels = collect_logits(net, cal_loader)
    temperature = fit_temperature(val_logits.detach(), val_labels)

    test_logits, test_labels = collect_logits(net, test_loader)
    raw = evaluate(test_logits, test_labels)
    cal = evaluate(test_logits, test_labels, temperature)
    prior = train_df["result"].value_counts(normalize=True).sort_index().values
    prior_ll = -float(np.log(np.maximum(prior[test_labels.numpy()], 1e-12)).mean())

    print(f"\nTemperature: {temperature:.3f}")
    print(f"Test ({raw['n']} matches, chronological holdout):")
    print(f"  accuracy      {raw['accuracy']:.3f}")
    print(f"  log-loss raw  {raw['log_loss']:.4f} -> calibrated {cal['log_loss']:.4f}")
    print(f"  brier raw     {raw['brier']:.4f} -> calibrated {cal['brier']:.4f}")
    print(f"  class-prior baseline log-loss: {prior_ll:.4f}")

    torch.save(net.state_dict(), model_path)
    maps = Mappings(team_vocab, league_vocab, mean, scale, temperature, support)
    maps.save(mappings_path)
    import json

    path = Path(mappings_path)
    path.write_text(
        json.dumps(
            dict(
                json.loads(path.read_text()),
                variant=variant,
                windows=[
                    dict(n=len(v), first=str(v.date.min()), last=str(v.date.max()))
                    for v in (train_df, val_df, cal_df, test_df)
                ],
            ),
            indent=2,
        )
    )
    print(f"\nSaved weights -> {model_path}\nSaved mappings -> {mappings_path}")

    return {
        "temperature": temperature,
        "test_raw": raw,
        "test_calibrated": cal,
        "baseline_log_loss": prior_ll,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", default=TRAINING_CSV)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING)
    train(csv_path=args.csv)
