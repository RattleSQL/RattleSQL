.PHONY: setup build proof

setup:
	@tools/setup

build: .local/rattlesql

.local/rattlesql: $(wildcard src/*.rt wire/src/*.rt) tools/build tools/setup
	@tools/setup
	@tools/build

proof:
	@tools/setup --proofs
	@tools/bazel build //:rattlesql

.PHONY: test
test: build
	python3 -m unittest discover -s tests -v

.PHONY: demo
demo: build
	python3 examples/demo.py

.PHONY: matrix
matrix: build
	python3 tools/matrix.py

.PHONY: trace
trace: build
	python3 tools/trace.py
