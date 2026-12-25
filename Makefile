PY ?= .venv/bin/python

setup:            ## virtualenv with everything the tests and experiments need
	python3 -m venv .venv && $(PY) -m pip install -q -e '.[dev,experiments]'
test:
	$(PY) -m ruff check . && $(PY) -m unittest discover -s tests -t .
smoke:            ## overhead and fault tests, no model needed
	$(PY) experiments/run.py smoke
reproduce:        ## every experiment (needs vLLM and the two models); writes runs/latest
	$(PY) experiments/run.py all
