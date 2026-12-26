"""Legacy entry point: never mutate a calibrated model in place."""


def retrain() -> None:
    print(
        "Automatic fine-tuning is disabled. Use python -m quantbet.season_runner train --help "
        "to build an isolated, freshly calibrated candidate."
    )


if __name__ == "__main__":
    retrain()
