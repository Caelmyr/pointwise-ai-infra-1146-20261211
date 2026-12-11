# Rig and render journals

Trial-sheet operators submit revised sheets of additive drive contributions. The rig technician seals the sheet set, arms one or more independent passes, and transfers short PCM drive files to the rig controller. Strike and texture channels use absolute sample-frame positions on the same booked duration. `preview` reads a drive span of the current or sealed spool, while `compare` examines ranges from two seals.

The journal stores one show. A dedicated lock file serializes writers. Replacing the journal keeps a reader from seeing a partially written receipt. A named seal records source contents independently of later edits. Revision retries are identified by the contents as well as the revision. Each pass has at most one outstanding file. The playback digest in `ack` is checked against the actual file attached to that ticket. Fetching never advances playback.

`meter` reports adjacent loads in the raw remaining source and starts at the last confirmed sample. The current release builds issuer output from source waveforms and records the measured windows in the receipt. The WAV header uses its own length, and the receipt relates that clip to the show's absolute time. `decode` only needs the file and can inspect a local subrange after the production journal has been archived.
