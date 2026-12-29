# Node.js reader

Use the public [C header](../rattlesql.h). Keep Node-API calls on the original JS thread.
Rattle uses a different callback stack. Calling V8 directly there can exhaust the stack on the first row.
For streaming, hold each borrowed row until JS copies it or cancels. For buffered queries,
copy all slices before returning from the native callback. Flush before an oversized row, send it
alone and discard unfinished batches on error. Test both sides of the row, field and payload bounds.
Join the reader before returning or propagating an exception. Do not let C pointers, V8 handles or JS exceptions cross those boundaries.

Return all integers as bigint, including rowids. Reject unsafe number inputs before converting them.
Test both byte images and paths, callback cancellation and errors with `make bindings-node`.
Pass even rejected parameters through tagged() in tools/node_package.py and unpack() in test.js.
Otherwise BLOBs cannot cross JSON and large integers can silently change before validation.
Use `make bindings-node-corpus` to compare SQLite types and names before any lossy JSON conversion.
Keep the development manifest private. Only [the registry tool](../../tools/npm_package.py) changes it
for npm. Exercise the [registry example](npm.md) after repacking the pinned SDK.
Keep the native module local to the package, and check the staged copy away from the source tree.
Resolve engine symbols at load time. Lazy binding can terminate Node on the first query when an
older library wins the loader search. Exercise both version directions with `make bindings-upgrade`.
