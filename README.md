# CueSpool

## Run locally with Python 3.11

```sh
export PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s tests -v
python3 -m cuespool demo
python3 -m cuespool bench --size 256
python3 -m cuespool fault-replay --seed 47 --size 12
```

## Rig handover

```sh
python3 -m cuespool open '{"show":"evening","frames":3}'
python3 -m cuespool sheet @examples/west.json
python3 -m cuespool sheet @examples/east.json
python3 -m cuespool seal '{"seal":"main"}'
python3 -m cuespool arm '{"pass":"hall","seal":"main","limit":150}'
python3 -m cuespool emit '{"pass":"hall","ticket":"opening","count":3}' --out opening.wav
python3 -m cuespool decode opening.wav
```

Send the `file.sha256` from the receipt to `ack` with its `pass` and `ticket` once the rig has executed the frames in that file. `fetch` with the ticket can recover it later. `--journal` goes before the command. [Operator requests](docs/SPEC.md) covers the HTTP interface and [storage notes](docs/DESIGN.md) describes published audio and playback positions.

## Acceptance walkthrough

```sh
PYTHONPATH=src python3 scripts/acceptance.py
```

Runs the real CLI in fresh processes (artifacts under `/tmp/cuespool-acceptance`): the same trial ingested as one whole sheet and as reversed micro-batches with a same-revision resend issues byte-identical WAV despite cross-order `+40000`/`-39998` cancellation; a second trial shows the adjacent-window gear tradeoff, an acknowledged front segment, a lowered limit, a reopened CLI claiming the remainder with the seam window checked against the old WAV's last frame, original-ticket fetch readback, an explicit `waiting` rejection when the new ceiling is impossible, and recovery. The same scenario is exercised over real HTTP by the checks in `tests/test_window_fix.py`.

## Optional container

```sh
docker compose up --build
```
