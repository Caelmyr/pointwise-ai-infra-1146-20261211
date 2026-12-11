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

## Optional container

```sh
docker compose up --build
```
