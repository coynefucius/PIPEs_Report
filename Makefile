# Clover Capital PIPE & structured equity report. Targets per docs/SPEC.md §16.
UV ?= uv
RUN = $(UV) run --quiet python -m pipereport.cli

.PHONY: setup test test-network probe phase0-test backfill daily qa league report cut freeze

setup:
	$(UV) sync

test:
	$(UV) run --quiet pytest -q

test-network:
	$(UV) run --quiet pytest -q -m network

probe:
	$(RUN) probe

phase0-test:
	$(RUN) phase0-test $(if $(DATE),--date $(DATE),)

# Later phases (they exit with "not built yet" until their phase lands)
backfill:
	$(RUN) backfill $(START)
daily:
	$(RUN) daily
qa:
	$(RUN) qa $(Q)
league:
	$(RUN) league $(Q)
report:
	$(RUN) report $(Q)
cut:
	$(RUN) cut "$(PARTY)" $(Q)
freeze:
	$(RUN) freeze $(Q)
