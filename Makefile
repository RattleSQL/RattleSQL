.DEFAULT_GOAL := build
.PHONY: setup build test demo matrix trace scale proof-tools proof-wire proof mutation verify

setup:
	@tools/setup

.PHONY: foundation-check
foundation-check:
	@tools/foundation

build: .local/rattlesql

.local/rattlesql: $(wildcard src/*.rt wire/src/*.rt) tools/build tools/setup
	@tools/setup
	@tools/build

test: build
	python3 -m unittest discover -s tests -v

demo: build
	python3 examples/demo.py

.PHONY: snapshot-demo
snapshot-demo: build
	python3 tools/snapshot_demo.py

matrix: build
	python3 tools/matrix.py

trace: build
	python3 tools/trace.py

scale: build
	python3 tools/scale.py

proof-tools:
	@tools/setup --proofs

.PHONY: check-graph
check-graph: proof-tools
	@tools/bazel build --nobuild //:rattlesql //bindings:librattlesql.so //transactions //writer:writer

proof-wire: proof-tools
	@tools/bazel build //wire

mutation: proof-wire
	python3 tools/mutation.py

proof: proof-tools
	@tools/bazel build //:rattlesql

verify: proof
	RATTLESQL_BIN=bazel-bin/rattlesql python3 -m unittest discover -s tests -v
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/matrix.py
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/joins.py
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/windows.py

.PHONY: context compact
context:
	@python3 tools/context.py

.PHONY: status
status:
	@python3 tools/context.py --status

compact:
	@python3 tools/context.py --compact

.PHONY: disk-proof
disk-proof:
	@tools/disk-proof

.PHONY: counterexample varint-case
varint-case: proof-tools
	@tools/bazel build //examples/varint
	python3 examples/varint/check.py tools/bazel

counterexample: proof varint-case
	python3 tools/mutation.py --replay

.PHONY: corpus
corpus: build
	python3 tools/corpus.py

.PHONY: package
package: proof
	python3 tools/package.py

.PHONY: projection
projection: build
	python3 tools/projection.py

.PHONY: footprint
footprint: build
	python3 tools/footprint.py

.PHONY: membership
membership: build
	python3 tools/footprint.py --membership

.PHONY: json-reads
json-reads: proof
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/json_reads.py

.PHONY: windows window-scale window-filter-scale window-predicate-scale window-text-scale
windows: build
	python3 tools/windows.py

window-scale: build
	python3 tools/window_scale.py

window-text-scale: build
	python3 tools/window_scale.py --numeric-text

window-predicate-scale: build
	python3 tools/window_scale.py --predicate

window-filter-scale: build
	python3 tools/window_scale.py --filtered

.PHONY: joins
joins: build
	python3 tools/joins.py

.PHONY: indexes
indexes: build
	python3 tools/indexes.py

.PHONY: bindings bindings-test bindings-corpus
bindings: proof-tools
	@tools/bazel build //bindings:librattlesql.so

bindings-test: bindings .local/transactions
	$(CC) -std=c11 -Wall -Wextra -Werror bindings/test_consumer.c -Lbazel-bin/bindings -lrattlesql \
	    -Wl,-rpath,'$$ORIGIN/../bazel-bin/bindings' -o .local/test-consumer
	PYTHONPATH=transactions python3 -m unittest discover -s bindings -v

.PHONY: optuna-report optuna-bench order-report digits-report article-report long-report
optuna-report: bindings-wheel
	python3 tools/direct_reports.py

long-report: bindings-wheel
	python3 tools/long_report.py

optuna-bench: bindings-wheel
	python3 tools/direct_reports.py --bench

digits-report: bindings-wheel
	python3 tools/direct_reports.py --digits

article-report: bindings-wheel
	python3 tools/direct_reports.py --articles

order-report: bindings-wheel
	python3 tools/direct_reports.py --orders

.PHONY: django-shadow
django-shadow: bindings
	python3 tools/django_shadow.py

.PHONY: application-shadow sqlalchemy-shadow wagtail-shadow
application-shadow: bindings
	python3 -m unittest discover -s tools -p test_application_shadow.py
	python3 tools/application_shadow.py all

sqlalchemy-shadow wagtail-shadow: bindings
	python3 tools/application_shadow.py $(@:-shadow=)

bindings-corpus: bindings build
	PYTHONPATH=bindings python3 tools/corpus.py --bindings

.PHONY: writer writer-test writer-fast-test
.local/writer: $(wildcard writer/src/*.rt wire/src/*.rt src/*.rt) tools/build tools/setup
	@tools/setup
	@tools/build --writer

writer-fast-test: build .local/writer
	RATTLESQL_WRITER=.local/writer python3 -m unittest discover -s writer -v

writer: proof-tools
	@tools/bazel build //writer

writer-test: writer build
	RATTLESQL_WRITER=bazel-bin/writer/writer python3 -m unittest discover -s writer -v
	python3 tools/mutation.py --writer

.PHONY: crash-demo cursor-demo rank-demo crash-sql wal-demo wal-readers wal-checkpoint crash-test crash-verify
.local/transactions: $(wildcard transactions/src/*.rt writer/src/*.rt wire/src/*.rt src/*.rt) tools/build tools/setup
	@tools/setup
	@tools/build --transactions

crash-demo: build .local/transactions
	@python3 transactions/crash.py

.PHONY: update-demo update-preview queue-cycle
queue-cycle: bindings
	@tools/bazel build //transactions
	RATTLESQL_TX=bazel-bin/transactions/transactions PYTHONPATH=bindings python3 transactions/queue_cycle.py

update-demo: bindings .local/transactions
	PYTHONPATH=bindings python3 transactions/update_demo.py

update-preview: bindings
	@tools/bazel build //transactions
	python3 tools/update_preview.py

cursor-demo: .local/transactions
	@python3 transactions/cursor_resize.py

rank-demo: .local/transactions
	@python3 transactions/rank_race.py

crash-sql: build .local/transactions
	@python3 transactions/sql_crash.py

wal-demo: build .local/transactions
	@python3 transactions/wal_capture.py

.PHONY: wal-catalogue
wal-catalogue: proof-tools
	@tools/bazel build //:rattlesql //transactions
	RATTLESQL_BIN=bazel-bin/rattlesql RATTLESQL_TX=bazel-bin/transactions/transactions \
	    PYTHONPATH=transactions python3 tools/wal_catalogue.py

wal-readers: build .local/transactions
	@python3 transactions/wal_readers.py

wal-checkpoint: build .local/transactions
	@python3 transactions/wal_checkpoint.py

crash-test: build .local/transactions
	python3 -m unittest discover -s transactions -v

crash-verify: proof
	@tools/bazel build //transactions
	RATTLESQL_BIN=bazel-bin/rattlesql RATTLESQL_TX=bazel-bin/transactions/transactions \
	    python3 -m unittest discover -s transactions -v

.PHONY: fault-test
fault-test: build .local/transactions
	python3 transactions/faults.py

.PHONY: power-test
power-test: build .local/transactions
	python3 transactions/power.py

.PHONY: reverse-demo
reverse-demo: build .local/transactions
	@python3 transactions/reverse.py

.PHONY: sequence-test
sequence-test: build .local/transactions
	python3 transactions/sequence.py

.PHONY: wal-counterexample crash-counterexample
wal-counterexample: proof
	@tools/bazel build //transactions
	python3 tools/mutation.py --wal

crash-counterexample: crash-verify
	python3 tools/mutation.py --crash

.PHONY: retry-demo
retry-demo: build .local/transactions
	@python3 transactions/retry.py

.PHONY: bindings-wheel
bindings-wheel: bindings
	python3 tools/python_wheel.py

.PHONY: bindings-node
bindings-node: bindings .local/transactions
	PYTHONPATH=bindings:transactions python3 tools/node_package.py

.PHONY: bindings-node-corpus
bindings-node-corpus: bindings build .local/transactions
	PYTHONPATH=bindings:transactions python3 tools/node_package.py --corpus

.PHONY: bindings-bench
bindings-bench: bindings-node
	PYTHONPATH=bindings python3 tools/driver_bench.py

.PHONY: bindings-upgrade
bindings-upgrade: bindings-wheel bindings-node
	python3 tools/binding_upgrade.py

.PHONY: preview-upgrade
preview-upgrade: bindings-wheel bindings-node
	PYTHONPATH=examples python3 tools/binding_upgrade.py --preview

.PHONY: bindings-indexes
bindings-indexes: bindings
	PYTHONPATH=bindings python3 tools/driver_indexes.py

.PHONY: bindings-kit
bindings-kit: bindings
	python3 tools/c_kit.py

.PHONY: preview bindings-preview
bindings-preview: preview
preview: proof bindings-kit bindings-wheel bindings-node
	PYTHONPATH=examples python3 tools/driver_preview.py

.PHONY: release-compare
release-compare:
	PYTHONPATH=examples python3 tools/release_compare.py

.PHONY: compatibility
compatibility: preview
	@tools/bazel build //transactions
	PYTHONPATH=examples python3 tools/compatibility.py

.PHONY: crash-replay
crash-replay: proof
	@tools/bazel build //transactions
	RATTLESQL_BIN=bazel-bin/rattlesql RATTLESQL_TX=bazel-bin/transactions/transactions \
	    python3 transactions/capture.py

.PHONY: dialect dialect-record
dialect: build
	python3 tools/dialect.py

dialect-record: proof
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/dialect.py --record

.PHONY: dialect-extra dialect-extra-record
dialect-extra: build
	python3 tools/dialect.py --extra

dialect-extra-record: proof
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/dialect.py --extra --record

.PHONY: dialect-navigation dialect-navigation-record
dialect-navigation: build
	python3 tools/dialect.py --navigation

dialect-navigation-record: proof
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/dialect.py --navigation --record

.PHONY: dialect-frames dialect-frames-record
dialect-frames: build
	python3 tools/dialect.py --frames

dialect-frames-record: proof
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/dialect.py --frames --record

.PHONY: turso-compare turso-extra
turso-extra: proof
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/turso_extra.py

turso-compare: proof bindings .local/transactions
	RATTLESQL_BIN=bazel-bin/rattlesql PYTHONPATH=bindings:transactions python3 tools/node_package.py --turso-compare

.PHONY: catalogue
catalogue: proof bindings .local/transactions
	RATTLESQL_BIN=bazel-bin/rattlesql PYTHONPATH=bindings:transactions python3 tools/node_package.py --catalogue

.PHONY: summaries
summaries: proof bindings .local/transactions
	RATTLESQL_BIN=bazel-bin/rattlesql PYTHONPATH=bindings:transactions python3 tools/node_package.py --summaries

.PHONY: text-seeks
text-seeks: proof bindings .local/transactions
	RATTLESQL_BIN=bazel-bin/rattlesql PYTHONPATH=bindings:transactions python3 tools/node_package.py --text-seeks

.PHONY: music
music: proof bindings .local/transactions
	RATTLESQL_BIN=bazel-bin/rattlesql PYTHONPATH=bindings:transactions python3 tools/node_package.py --music

.PHONY: workloads workloads-record
workloads workloads-record: proof bindings .local/transactions
	RATTLESQL_BIN=bazel-bin/rattlesql PYTHONPATH=bindings:transactions python3 tools/node_package.py \
	    $(if $(filter workloads-record,$@),--record-workloads,--workloads)

.PHONY: features features-record
features features-record: proof
	RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/features.py $(if $(filter features-record,$@),--record)
