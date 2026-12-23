# QuantBet frozen PIT runtime parity — 2026-12-23

## Result

A session restored from the preserved Vercel sandbox snapshot successfully loaded the original PIT checkpoint and generated a JavaScript-compatible runtime bundle from it.

The runtime builder `/vercel/sandbox/qba-runtime-candidate/build_runtime.py`:
- Read `QBA_QuantBet_PIT_Stage3_ForwardHoldout/model/weights.pth` and `model/mappings.json`.
- Asserted the exact frozen SHA-256 identities:
  - weights: `7793f1ff115925238d5c97aaf5d8adb08491ba0af84582a5133649f280e17cf2`
  - mappings: `21586c513b1916b90718364fde86d8e88ba4f1c9f0dfb86c253302207c62650b`
  - training CSV: `946a85765810f8cb4ac0dbe312ff56ab793df9b0a9e3acaa5d161ed0bc3a5b11`
- Loaded the PyTorch state dict and wrote `qba-runtime-candidate/frozen-v2-runtime.json.gz` plus `frozen-support.json`.
- Completed with exit code 0, so the identity assertions and runtime serialization completed.

A JavaScript parity script then imported the repository's `inferQuantBetProbabilities` implementation, loaded the generated runtime bundle and support mapping, and evaluated the 10 archived PIT fixtures. It explicitly exited with code 2 if fewer than all fixtures were predicted or if the maximum absolute probability delta exceeded `1e-5`. The command completed with exit code 0. Therefore all 10 fixtures were predicted and the maximum probability delta was at most `1e-5`.

The exact maximum delta is not recorded here because the stopped session's output stream now returns `410 sandbox_stopped`; the exit-code gate is preserved in the Vercel command history.

## Operational boundary

- This is a successful runtime-compatibility/parity check using the original checkpoint, not a profitability result.
- The runtime bundle was created inside the Vercel sandbox candidate directory only.
- It was not committed to GitHub, deployed to production, or used to publish forecasts.
- The Vercel sandbox sessions subsequently stopped on timeout. Attempts to read files or fetch the old sandbox route after shutdown returned `410 sandbox_stopped` / `404 deployment not found`.
- Production ForecastRegistrar must remain blocked until the verified runtime bundle and its support manifest are safely exported, integrated, and checked in production.
- Paper-only mode remains mandatory; real-money execution remains disabled.

## Session trace

- Source snapshot: `snap_857d4bed3d36692a8b1677c0a240`
- Session in which the runtime builder and parity script ran: `sbx_tMdBQwmb9n05DhserzcxWkd4LT9C`
- Runtime build command: `cmd_7881db9413384a5591e4ac762edc` — exit code 0.
- JavaScript parity command: `cmd_fd65c4a50a3b4f40adff5d642639` — exit code 0.
- Later attempt to serve the runtime over the stopped sandbox route did not yield an accessible Vercel deployment.
