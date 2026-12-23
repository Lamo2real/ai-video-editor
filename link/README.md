# Cutline Link

A small Python program (3.9+, standard library only) that runs next to **DaVinci Resolve Studio**. It asks the Cutline
site for work, builds and renders the video in Resolve, and sends it back. It only makes outgoing HTTPS requests.
The contract is in [docs/RESOLVE.md](../docs/RESOLVE.md).

In Resolve: Preferences > System > General > **External scripting using: Local**, then restart Resolve. The free
version cannot do this.

```sh
python3 link/build.py cutline-link.pyz           # one file, same bytes every time
python3 cutline-link.pyz pair ABCD-EFGH          # code from the app; then keeps running (--no-run: only connect)
python3 cutline-link.pyz run | status | unpair
```

`run` exits with 3 when this computer is not connected (any more) and 4 when another helper is running.
Token, log and downloads live in `~/Library/Application Support/Cutline Link` or `%APPDATA%\Cutline Link`.

| File | What it does |
|---|---|
| `worker.py` | the loop, the lease, turning problems into sentences |
| `cloud.py`, `config.py` | HTTPS, token, cache, lock, bundled files |
| `resolve_app.py` | finds, opens and connects to Resolve |
| `builder.py` | project, timeline, sound |
| `look.py` | all the maths: frames, zoom, joins, captions |
| `fusion.py` | one Fusion composition per shot |
| `ops.py`, `allowlist.json` | the AI's extra steps. **Security boundary**; the backend has a copy of the list |
| `render.py` | render and wait |

Tests use a strict fake Resolve: `cd link && python3 -m pytest`.
