# POFOTEST make include.
#
#   POFOTEST ?= ../POFOTEST
#   include $(POFOTEST)/pofotest.mk
#
# Test card (A: image + <image>.id, with AUTOEXEC.BAT and RUN.BAT):
#   $(eval $(call pofotest_card,build/ccma_ram,$(COMS)))
#
# venv with pytest + pofotest (editable) in $(POFOTEST_VENV):
#   make pofotest-venv

POFOTEST_DIR := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
POFOTEST_PY ?= python3
POFOTEST_VENV ?= .venv
POFOTEST_SRCS := $(wildcard $(POFOTEST_DIR)/pofotest/*.py $(POFOTEST_DIR)/pofotest/mame/*.py)

# $(1) image, $(2) files
define pofotest_card
$(1): $(2) $(POFOTEST_DIR)/pofotest/card.py
	@mkdir -p $$(@D)
	PYTHONPATH=$(POFOTEST_DIR) $(POFOTEST_PY) -m pofotest card $$@ $(2)
endef

.PHONY: pofotest-venv
pofotest-venv:
	$(POFOTEST_PY) -m venv $(POFOTEST_VENV)
	$(POFOTEST_VENV)/bin/pip install pytest -e $(POFOTEST_DIR)
