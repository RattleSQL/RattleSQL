# Python package

Keep the native adapter independent of SQLite. Only the opt-in shadow module imports sqlite3.
Preserve SQLite cursor behavior and errors. Never replay a query or a Python callback on the live connection.
Keep reports free of identifiers, literals, parameters, rows and diagnostics. Check both imports with
`make bindings-test bindings-wheel`, including installation away from the checkout.
