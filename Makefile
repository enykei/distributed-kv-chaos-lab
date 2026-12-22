PYTHON ?= python
TARGETS = up down ingest benchmark chaos infer test all package
.PHONY: $(TARGETS)
$(TARGETS):
	$(PYTHON) lab.py $@
