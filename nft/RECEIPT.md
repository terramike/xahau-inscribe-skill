# Genesis Reconstruction Card — receipt (2026-12-21)

The Xahau edition's Genesis card. One token, minted once, verified on
a validated ledger before this receipt was written.

## The token — a URIToken (not an XLS-20 NFToken)

- **URITokenID:** `49018FEDA7A59A853650CF44CAE0226C9D55805D22A437F5F26020024A2E65EE`
- **Issuer / owner:** `rMRAQq9hF5SizzQnTgf1TGHtCeppcZTX6i` (the inscription wallet)
- **Mint tx:** `5606E3426597695A14C0CA1AC17E68C8357D2B5A622CC872282B252927852C73`
  — `tesSUCCESS`, validated ledger 27995500, fee 2,000 drops
- **Flags:** 1 (`tfBurnable`) · **Digest:** `3A53563383DD11A4268AD517675D836E0525F9CEAC00F8F99BED93F47EB2C505`
  (SHA-256 of the pinned metadata JSON, byte for byte)
- **URI (the NFT's pointer):** `ipfs://bafkreib2knldha65cgscncwvc5tv3a3oaus7ttvmad4ptg7nsp2h5mwfau`

**Why a URIToken:** the mirrored plan called for an XLS-20
`NFTokenMint`, but that transaction type is amendment-disabled on
Xahau — the first (and only) attempt returned `temDISABLED`, was
never applied, charged no fee, and consumed no sequence (verified:
the account sequence and balance were unchanged before the real
mint). Xahau's native equivalent is the URIToken, so the card was
minted as one instead: same job — one unique, issuer-bound token
whose URI carries the reconstruction metadata. Two format
differences to know: URITokens have **no taxon field** (a token's
identity is its issuer + URI, and a duplicate mint of the same pair
fails with `tecDUPLICATE`), and there is no transferable flag —
transfer happens through URIToken sell offers, while flag 1 keeps
the token burnable by the issuer, as the XRPL card was.

## What the card points at (all pins fetch-back verified)

- **Metadata:** IPFS `bafkreib2knldha65cgscncwvc5tv3a3oaus7ttvmad4ptg7nsp2h5mwfau`
  (`nft/metadata.json` — name "xahau-inscribe — Genesis
  Reconstruction Card"; the full instructions are in its
  description, so no agent needs any link to use them)
- **Image:** `nft/reconstruction-card.png` — IPFS
  `bafkreialpplm346dmhpltyxe7nxowgii4twg7okgduyq2whq4idr4dgr6e`
- **Instructions:** `nft/qr-payload.txt` — IPFS
  `bafkreif63ipawerj5dlhv3bikgcs3s6gw2mhxuvpthlhxrvnahz3lt5scu`

## The QR — gateway lesson applied

The XRPL edition's Field Report #1 recorded that ipfs.io and
dweb.link rate-limited (HTTP 429) the agent rebuilding from that
card, and that its QR pointed at ipfs.io alone. This card's QR
therefore encodes the **Pinata dedicated gateway** URL for the
instructions file —
`https://turquoise-negative-mole-360.mypinata.cloud/ipfs/bafkreif63ipawerj5dlhv3bikgcs3s6gw2mhxuvpthlhxrvnahz3lt5scu`
— and the payload text plus metadata name the fallback gateways
(ipfs.io, dweb.link) explicitly, so a stranded agent can swap the
host and keep the CID. QR version 7, generated locally and
**decode-verified with zxing** (the decoded text matches the URL
exactly) before anything was pinned or minted.

## The inscriptions this card rebuilds (xahau-mainnet, NetworkID 21337)

- **SKILL.md** (9,970 bytes, 12 chunks):
  `83dbcff5531414cf1e8505e7106b15c7f32a433c513fd4069301239d9782c078:7e4499e6ca63b562f40a1a6ff9a75177a2064578d3c75b68614f1800da0323c8`
- **xahau-inscribe-0.1.0.tar.gz** (78,550 bytes, 84 chunks):
  `81aa03de517fc19084a92a3b40adf3fa701f2b6923f5d8bd56110f50d3fbe310:e84ce3f23047a7be74be344a3cfff179791edcdacb2596b3f51d241cd7bf2319`

Both were fetched back byte-identical at release time (see
`results-release/SUMMARY.json`). Note: the SKILL.md manifest hash
above is the full value read from the on-ledger manifest — the
release summary's copy of it was truncated; the ledger is
authoritative.
