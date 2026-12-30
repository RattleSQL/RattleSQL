# Django snapshot reader

Use Django's SQLite compiler and converters only. Keep connections, probes and cursors on
RattleSQL. SQLite's creation and client helpers can write or remove files. Keep them disabled.
Check the installed driver against Django with SQLite connections blocked. Include a tied
timestamp, escaped percent, attempted write and failed transaction.
