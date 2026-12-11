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
