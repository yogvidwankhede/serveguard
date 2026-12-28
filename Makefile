PY ?= .venv/bin/python
PYTHON ?= python3   # 3.11 or newer, used once to make .venv

setup:            ## virtualenv with everything the tests and experiments need
	$(PYTHON) -m venv .venv && $(PY) -m pip install -q -e '.[dev,experiments]'
demo:             ## one request through the gateway, no model needed
	PY=$(PY) scripts/demo.sh
test:
	$(PY) -m ruff check . && $(PY) -m unittest discover -s tests -t .
smoke:            ## overhead and fault tests, no model needed
	$(PY) experiments/run.py smoke
stack:            ## deployment test with docker compose (stand-in model)
	$(PY) scripts/stack_test.py
reproduce:        ## every experiment (needs vLLM and the two models); writes runs/latest
	$(PY) experiments/run.py all
