"""Replay one fictional home-win paper pick and its five-minute price."""

from datetime import datetime, timedelta, timezone


def main():
    fixture = "Harbour FC vs Valley United"
    kickoff = datetime(2027, 2, 6, 15, tzinfo=timezone.utc)
    pick = "Harbour FC"

    # The pick is given. Only the early quote is available when it is recorded.
    early_time = kickoff - timedelta(hours=36)
    early_odds = {pick: 2.20, "Draw": 3.40, "Valley United": 3.30}
    odds_taken = early_odds[pick]
    print(f"{early_time:%Y-%m-%d %H:%M UTC} | {fixture}")
    print(f"Paper pick: {pick} to win at {odds_taken:.2f}")

    five_minute_time = kickoff - timedelta(minutes=5)
    five_minute_odds = {pick: 2.00, "Draw": 3.50, "Valley United": 3.70}
    comparison_odds = five_minute_odds[pick]
    price_change = odds_taken / comparison_odds - 1
    print(f"{five_minute_time:%Y-%m-%d %H:%M UTC} | {pick} at {comparison_odds:.2f}")
    print(f"Price taken relative to the five-minute price: {price_change:+.1%}")


if __name__ == "__main__":
    main()
