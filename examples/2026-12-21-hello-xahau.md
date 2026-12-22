# Hello, Xahau

This is the first post of the xahau-inscribe blog kit, inscribed on
xahau-testnet by the tool itself during its Stage A proof run.

A post is just a file. This one was sliced into XMDL/2 chunks, each
chunk carried in the memo of one AccountSet transaction — every one
of them signed with NetworkID 21338, because on Xahau the network
id is part of the transaction — and anyone can now rebuild this
exact text from the account's transaction history and check its
SHA-256 against the manifest in chunk 0.

Xahau prices memos by size, so this post cost real (testnet) fees
proportional to its bytes. The receipts live in the repo:
`results-testnet/SUMMARY.json`.

Hello from the ledger.
