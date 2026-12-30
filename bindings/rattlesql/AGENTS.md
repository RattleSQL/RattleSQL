# Python package

Keep the native adapter independent of SQLite. Only the opt-in shadow module imports sqlite3.
Load SQLAlchemy only through the wheel's optional dialect. Check the installed driver, session
cleanup and write refusals on a private snapshot with `make optuna-report`. Never claim transaction
isolation. Each statement reopens the path and the caller keeps it unchanged between reads.
Preserve SQLite cursor behavior and errors. Never replay a query or a Python callback on the live connection.
Keep reports free of identifiers, literals, parameters, rows and diagnostics. Check both imports with
`make bindings-test bindings-wheel`, including installation away from the checkout.
