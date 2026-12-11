# unfr0zen attribution

`scripts/j49_bch.py` ports the BCH4 field, parity, syndrome, Berlekamp-Massey
and Chien-search implementation from unfr0zen's
[`crates/unfr0zen-core/src/j49/nand.rs`](https://github.com/unfr0zen/unfr0zen/blob/v0.6.4/crates/unfr0zen-core/src/j49/nand.rs).
`scripts/j49_jffs2.py` adapts CRC and version-ordered reconstruction from
[`crates/unfr0zen-core/src/j49/jffs2.rs`](https://github.com/unfr0zen/unfr0zen/blob/v0.6.4/crates/unfr0zen-core/src/j49/jffs2.rs).

Original project: [unfr0zen/unfr0zen](https://github.com/unfr0zen/unfr0zen).
Original copyright and license remain with its respective authors. The source
files contain no separate individual copyright notices. The upstream GPL v3
license is included verbatim as [LICENSE](LICENSE).

Source-file SHA-256 values, checked against the downloaded source:

- `nand.rs`: `55762dbaf24cacd55e10f4a58bd4f2f1af0dcda096d2799c4d02a4e7cdbc52d5`
- `jffs2.rs`: `5b77bbfeb8b792c924cea6d3985e2fb7f41eadc2fd860385c80cf093825b579e`
- `LICENSE`: `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986`

Modified on 2026-12-10: Python port; post-correction parity verification;
per-sector correction records; root-only, read-only inspection; strict CRC and
fragment-coverage failures; allowlisted asset extraction and OTA comparisons.
These four inspection modules/tests (`j49_bch.py`, `j49_jffs2.py`,
`inspect_j49_ecc.py`, `test_j49_ecc.py`) are distributed under GPL-3.0-only,
without any warranty, including merchantability or fitness for a particular
purpose. This notice does not change the license of other repository files.

No upstream firmware, proprietary fonts, private NAND data or corrected output
is included in this repository. The tool has no USB or NAND-writing interface.
