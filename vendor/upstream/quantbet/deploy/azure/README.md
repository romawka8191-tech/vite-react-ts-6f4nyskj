# QuantBet season service

Stage a reviewed, root-owned copy of the whole checkout at `/opt/quantbet`
on an already provisioned Linux host with Python 3.11+, systemd, a `quantbet`
account, timezone data, and SQLite with JSON support. Keep service data under
`/var/lib/quantbet`. Preserve the original database and scores before rollout.
Use the matching QuantData projection and QuantOffice consumers for policy v3.

1. Stop the existing timers for a coordinated upgrade. Finish in-flight jobs.
2. Verify the release using `python3 -B -m quantbet.release` from the checkout.
   Compare the installed `/etc/quantbet/source.sql` with the reviewed query.
   The installer requires an exact match. Keep the projection directory
   `/var/lib/quantbet-feed` root-owned and source access restricted.
3. Run `deploy/azure/install.sh` as root. It verifies the pre-staged files
   and installs all three timers. It leaves application data in place.
4. Inspect the journal for all three units. Confirm the dashboard sees checks,
   releases, balance history, revision events and fresh evidence. Review repeated
   quote or history failures and shadow availability by fixture.
5. To roll back, stop timers and restore the prior application and unit files.
   Retain v3 decisions and proofs for audit. Use a compatible dashboard.
   Never delete disputed results to force a settlement.

The paper service reads a local feed every minute. Results refresh at
04:30, 10:30, 16:30 and 22:30 UTC. Older unresolved fixtures rotate through
rechecks. The 04:30 job also checks a previously matched day per sport.
The learner runs 15 minutes after each scheduled refresh. Only the score
refresh needs network access. The training stack is unnecessary for inference.

## Calibration

The frozen runtime and v3 policy define a new cohort. Forty fresh verified
forecasts can start a trial. Require at least 50 later forecasts and at least
25 picks over five kickoff dates for both active and candidate selections.
In each of the three groups, require a log-loss gain of at least 0.005 against
the active model, a lower Brier score, and improvements in both scores against
the early market. A passing trial waits for human review of the metrics,
league coverage, paired samples and source hashes in `learning_rounds`.

Only an approved trial can change future paper predictions. The explicit command
is `python3 -m quantbet.learning --ledger /var/lib/quantbet/paper.sqlite --approve-trial ID`.
Never put approval flags in timers. Reopened evidence invalidates affected rounds
and their descendants before scoring. Old decisions retain their original version.

## Release maintenance

After intentional source changes, review the diff and run `python -m quantbet.release --write`
to update the checksum inventory. CI checks that inventory against the checkout.
Hashes establish consistency with reviewed bytes. They cannot authenticate an
untrusted release on their own.
