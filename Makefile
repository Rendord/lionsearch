.PHONY: bootstrap build check lint typecheck test conformance codegen codegen-check clean-caches

PY := uv run

bootstrap:
	uv sync
	npm install

build:
	npm run build --workspaces --silent

codegen:
	./scripts/codegen

# Fails if the committed generated files are stale.
codegen-check: codegen
	git diff --exit-code -- python/client/src/lionsearch/v1 typescript/client/src/gen \
		python/mcp/src/lionsearch_mcp/_schema.py python/mcp/src/lionsearch_mcp/_tools.py \
		typescript/mcp/src/schema.ts typescript/mcp/src/tools-def.ts

lint:
	$(PY) ruff check python tests
	$(PY) ruff format --check python tests
	npx eslint typescript

typecheck: build
	$(PY) mypy python tests
	npx tsc -p typescript/client/tsconfig.json
	npx tsc -p typescript/mcp/tsconfig.json

check: lint typecheck

# Both clients against the shared fixtures in conformance/.
conformance:
	$(PY) pytest python/client/client_tests/test_conformance.py -q
	npx vitest run --root typescript/client test/conformance.test.ts

# Everything: unit, conformance, stdio end-to-end, cross-language.
test: build
	$(PY) pytest -q
	npm test --workspaces --silent
