.PHONY: setup build proof

setup:
	@tools/setup

build: .local/rattlesql

.local/rattlesql: $(wildcard src/*.rt) tools/build tools/setup
	@tools/setup
	@tools/build

proof:
	@tools/setup --proofs
	@tools/bazel build //:rattlesql
