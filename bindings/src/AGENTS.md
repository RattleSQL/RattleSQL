# Rattle adapter

Keep the adapter thin. Use [the native library](../../src/lib.rt) for execution. Do not parse SQL, encode
JSON, write diagnostics to a console or open files independently here. Check length-delimited UTF-8 inputs
before opening a database. Keep the ABI's unsafe export annotations isolated from the engine.

Route paths through `Database::open` and complete images through `Database::from_image`.
Keep one execution and diagnostic path for both. Copy the image into owned memory before execution.

Use `wire::parameter_bytes` on the shared parameter buffer. Reject a failed range before UTF-8 decoding.
The text and BLOB lengths include embedded zeros. Use the bad ranges in `../test_consumer.c`.

Deliver column names from the prepared statement exactly once, before scanning. Test an empty
result, cancellation in either callback and the original C signatures with `make bindings-test`.

The compiler's foreign call rules are in `.local/toolchain/rattle/compiler/backend/abi/ffi/README.md`.
Revisit field layout and callback lifetimes after any compiler change.
