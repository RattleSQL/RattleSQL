# Node.js reader

Use the public [C header](../rattlesql.h). Keep Node-API calls on the original JS thread.
Rattle uses a different callback stack. Calling V8 directly there can exhaust the stack on the first row.
Hold each borrowed row until the JS thread copies it or cancels. Join the reader before returning or
propagating an exception. Do not let C pointers, V8 handles or JS exceptions cross those boundaries.

Return all integers as bigint, including rowids. Reject unsafe number inputs before converting them.
Test both byte images and paths, callback cancellation and errors with `make bindings-node`.
Use `make bindings-node-corpus` to compare SQLite types and names before any lossy JSON conversion.
Keep the native module local to the package, and check the staged copy away from the source tree.
