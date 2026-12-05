# stage3_minhash

Rust conversion step 1 (Stage 3 dedup). Bit-exact `datasketch` `MinHash(num_perm=128, scheme="legacy")` fingerprints
(numpy `RandomState(1)` MT19937 permutations, SHA1-32 item hash). LSH banding and the Redis store stay in Python.

    cargo build --release --manifest-path stage3_minhash/Cargo.toml
    set STAGE3_RUST_MINHASH=1     # default off; falls back to Python on any failure

Parity: `tests/unit/test_stage3_minhash_rust_parity.py`. Local crawl check: `python scripts/stage3_rust_local_e2e.py`.
