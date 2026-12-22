# XMDL Format

The full normative spec is `SPEC.md` in the repo. This page is
the working summary. **The format is shared with the XRPL
edition** — one format across the protocol family; an XMDL
inscription decodes the same way on either network. On Xahau,
every carrying transaction additionally sets the network's
**NetworkID** field (21338 testnet / 21337 mainnet); reads need
no NetworkID, just the node.

Two versions exist. **XMDL/2** (current, written by v0.2.1+ of
the XRPL edition and by this edition) is the default; **XMDL/1**
(the 2026-12-21 spike format) remains decodable forever — the
spike inscriptions are on testnet history permanently.

## Transport

One chunk per transaction, carried in a single Memo:

| Field | Value |
|---|---|
| Tx type | `AccountSet` (moves no value) |
| `MemoType` | hex of ASCII `M1` |
| `MemoFormat` | *(absent — every metadata byte is a payload byte lost)* |
| `MemoData` | header (61 B) + data (≤ 954 B), hex-encoded; ≤ 1,015 raw bytes total |

The whole-memo ceiling is a rippled cap (~1,024 B),
binary-searched on XRPL testnet and confirmed identical on
Xahau testnet.

## Header (61 bytes, integers big-endian)

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | magic `XMDL` |
| 4 | 1 | version (1 or 2) |
| 5 | 4 | chunk_index (0 = manifest, 1..N = data) |
| 9 | 4 | total_chunks (including manifest) |
| 13 | 16 | model_id = first 16 bytes of the inscribed blob's SHA-256 |
| 29 | 32 | SHA-256 of this chunk's data section |
| 61 | ≤954 | data section |

## Chunk 0 is the manifest; the file is chunks 1..N−1

**Chunk 0's data section is the manifest, not file content.**
The file's bytes are chunks 1 through total−1, concatenated in
index order. (Getting this wrong rebuilds a file with the
manifest JSON glued to its front — the reference reader's test
caught exactly that bug.)

The manifest is a JSON object, serialized canonically in XMDL/2
(UTF-8, keys sorted, compact separators). Its file-name field is
spelled **`filename`**:

```json
{"format": "XMDL/2", "filename": "SKILL.md", "size_bytes": 9970,
 "sha256": "<sha256 of the inscribed blob, hex>",
 "chunk_data_bytes": 954, "data_chunks": 11,
 "description": "free text",
 "manifest_sha256": "<sha256 of the canonical manifest without this field>"}
```

## Identity

An inscription's identity is the pair **(content `sha256`,
`manifest_sha256`)**, written `<sha256>:<manifest_sha256>`.
Fetching requires a trusted identifier (the full id, the full
content hash, or the 16-byte model_id). An account scan alone
never identifies an inscription — that is what stops forged
foreign-account memos from poisoning a rebuild. The
[inscriptions feed](https://terramike.com/inscribe/) publishes
these identities for both editions.

## Decoding rules (summary)

1. Header exactly as tabled; data section ≤ 954 B; whole
   MemoData ≤ 1,015 B.
2. `chunk_index < total_chunks`; totals consistent across all
   chunks of an inscription, and bounded before any allocation.
3. Each chunk's SHA-256 verified against its header before
   acceptance.
4. Provenance: a chunk counts only from a transaction that
   originates from the inscription account, is an AccountSet, is
   validated, and has `TransactionResult == tesSUCCESS`.
5. Manifest schema validated; `data_chunks` exactly
   ⌈size_bytes / 954⌉.
6. Conflicting duplicates (same model + index, different
   bytes): the first validated occurrence in ledger order wins.
7. Reconstruction must match `size_bytes` exactly and hash to
   the manifest `sha256`; anything else is not the file.

## XMDL/1 vs XMDL/2

- Same header, version byte 1 vs 2.
- XMDL/1 manifest has no `manifest_sha256`; its identity is the
  content `sha256` / model_id alone.
- XMDL/1 encryption (v0.2) used AES-256-GCM with no associated
  data; XMDL/2 binds the manifest metadata into the GCM tag as
  associated data, and accepts exactly one KDF parameter set
  (scrypt N=2^17, r=8, p=1, dklen=32). Decoders accept the legacy
  shape for XMDL/1 manifests only. The encryption AAD string is
  `xrpl-inscribe-enc/1` in **both** editions on purpose — one
  format, shared constants.

## Encryption disclosure

Even encrypted, the public manifest permanently reveals the
filename, the approximate size, and the plaintext SHA-256 —
which identifies known or guessable files without decrypting
anything. `--encrypt` hides content, not existence or identity.
