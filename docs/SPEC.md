# Operator requests

Use GET `/healthz`, GET `/routes`, GET `/overview`, or POST `/api/<action>` with JSON. Command names match the POST action. Unknown objects return 404 over HTTP, invalid requests 422. A non-JSON request uses 415. The CLI exits with status 2 on a rejected operation.

| Action | Request |
|---|---|
| open | `show`, `frames` (1 to 48000) |
| sheet | `name`, positive `revision`, `rows` of `[frame, track, sample, mute?]` |
| survey | Empty object |
| seal | `seal` |
| preview | Optional `seal`, `start`, `stop` |
| compare | `left` and `right` seal names, optional `start` and `stop` |
| arm | `pass`, `seal`, `limit`, optional `mode` (`balanced` or `notch`) |
| meter, status | `pass`; meter accepts optional `count` |
| emit | `pass`, `ticket`, positive `count` |
| ack | `pass`, `ticket`, `sha256` |
| fetch | `ticket` |
| setting | `pass`, `limit`, optional `mode` |
| ledger | Empty object |
| marks | Optional `seal`, `marks` array of absolute frame positions |
| itinerary | `pass`; lists pending and acknowledged deliveries in order |
| origin | Optional `seal`, `start`, `stop`; lists contributing sheets and coverage |
| envelope | Optional `seal`, `start`, `stop`, `width`; reports block peaks and quiet frames |

Coordinates are zero-based and intervals are half-open. Tracks are `strike` and `texture`; input samples are signed 16-bit integers and muting removes a contribution. Two contributions on the same track and frame within one sheet both count. Sending identical data at the same revision is a retry even if row order differs. Relative file coordinates start at zero. Files are two-channel little-endian signed 16-bit PCM at 8000 Hz. Use `file.sha256` as playback confirmation, and the base64 `audio` field or CLI `--out` to obtain the byte stream.

## Master and amplifier window contract

The sealed master is the exact integer sum of every non-muted record at its absolute frame and actuator. Sheet subtotals are never clamped before cross-sheet addition, so an over-range subtotal from one order can cancel another order; only the merged master is clamped once to signed 16-bit. Whole-sheet, micro-batch, reversed-order and same-revision resend intake of the same material therefore produce the same master and, under the same pass settings and segmentation, byte-identical WAV files. `preview` and `emit` mix the same sealed snapshot.

The amplifier `limit` bounds every adjacent two-frame window: for frames `i-1` and `i`, the sum of squares of all four actually emitted samples (both channels, both frames) must be `<= limit` (strictly greater is an overload). Each frame's two channels share one gain gear from `0, 1/4, 1/2, 3/4, 1` (step numerators `0..4` over 4); multiplication is followed by truncation toward zero (`|v|*step//4` with the sign restored). A window-aware dynamic program chooses the gear sequence that satisfies every window while maximising retained emitted energy; gear 0 keeps the frame as a silent beat, so frames are never deleted, retimed or replaced wholesale. For a new segment the first window is checked against the pass card's `last` sample pair — the actual last frame of the previously acknowledged WAV (the seam). `emit` re-decodes the WAV bytes it issues and reports the measured `summary.windows` (absolute end-frame labels in `summary.tradeoff.window_end_frames`), per-gear runs, every attenuated/stopped frame with its raw and emitted samples, the affected range and a Chinese `tradeoff.message` explaining the choice.

After `ack`, `setting` may lower the limit while no delivery is outstanding. If the fixed executed seam frame alone already draws more than the new limit, no legal continuation exists (stopping the new first frame cannot repair the seam window): `emit` rejects with a `waiting:` `ValueError` (CLI exit 2, HTTP 422) carrying the seam evidence, leaves cursor, `last`, pending slot, tickets and journal serial untouched, and issues no ticket. Raising the limit with `setting` and re-issuing the preserved span resumes normally. Old tickets remain fetchable by their original ticket name and their WAV digest is bound to the receipt.
