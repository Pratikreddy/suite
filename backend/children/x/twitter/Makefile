.PHONY: install test doctor status export

install:
	.venv/bin/pip install -e "backend[dev]"

test:
	.venv/bin/python -m py_compile $$(find backend/src backend/tests -name '*.py' -print)
	.venv/bin/python -m pytest -q backend/tests

doctor:
	.venv/bin/twit doctor

status:
	.venv/bin/twit status

export:
	.venv/bin/twit export palimpsest
