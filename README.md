# Clover Capital PIPE & Structured Equity Report: pipeline

Builds the quarterly report described in [`docs/SPEC.md`](docs/SPEC.md). Current state: [`docs/STATUS.md`](docs/STATUS.md).

```bash
make setup          # uv venv + dependencies (Python 3.12)
cp .env.example .env  # then set SEC_USER_AGENT and, from Phase 2, ANTHROPIC_API_KEY
make test           # offline tests
make probe          # source reachability -> docs/source_probe.md
make phase0-test DATE=2026-11-30
```

Docs: [SOURCE_ACCESS](docs/SOURCE_ACCESS.md) · [DECISIONS](docs/DECISIONS.md) · [DATA_DICTIONARY](docs/DATA_DICTIONARY.md) · [RUN_LOG](docs/RUN_LOG.md)
