.PHONY: install test lint typecheck demo clean build qualify

install:
	python -m pip install -c constraints/qualification.txt -e ".[dev]"

test:
	python -m pytest --cov=prepayguard --cov-branch --cov-fail-under=80

lint:
	python -m ruff format --check .
	python -m ruff check .

typecheck:
	python -m mypy src

demo:
	python -m prepayguard.cli demo --config configs/demo.yaml --output outputs/demo

build:
	python scripts/build_release.py
	python -m twine check --strict dist/*

qualify:
	python scripts/qualify_local.py --profile standard

clean:
	python -c "from pathlib import Path; import shutil; [shutil.rmtree(p, ignore_errors=True) for p in [Path('build'), Path('dist'), Path('outputs/demo')]]"
