# Python package

Keep the native adapter independent of SQLite and the optional ORMs. Only shadow mode and the
standalone snapshot helper open SQLite connections. Django imports its SQLite compiler.
Block SQLite connections before loading either ORM in `make optuna-report article-report`. Check session
cleanup and write refusals. Never claim transaction isolation.
Each statement reopens the path and the caller keeps it unchanged between reads.
Preserve SQLite cursor behavior and errors. Never replay a query or a Python callback on the live connection.
Keep shadow reports free of identifiers, literals, parameters, rows and diagnostics. Check both imports with
`make bindings-test bindings-wheel`, including installation away from the checkout.
