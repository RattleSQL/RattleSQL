# Experimental foreign interface

The checked Rattle library owns database behavior. Foreign entry points are unproved. Keep them in this
separate Bazel package and never change a checked target's proof mode to satisfy a binding build.

- Keep the public C header, Rattle exports and Python declarations aligned. Test the same rows with both consumers.
- Treat slices as pointer and length pairs. Borrow rows only inside the callback. Copy retained data before return.
  Keep the library loaded for the life of the process. Link the shared image with nodelete.
- Keep paths and byte images distinct, even when Python receives a bytes path. Never treat a failed open
  as permission to read the file alone. Run `make bindings-corpus` to check both sources on identical data.
- Compare typed output with SQLite, including embedded NULs, empty BLOBs and both integer limits.
  Run the callback failure path as well as successful queries. Do not publish a stable API claim.
- `make bindings-test` supplies the isolated writer and test helpers from transactions/.
  Use them only on fresh temporary fixtures. Check refusal with a journal, then compare the
  closed snapshot after independent recovery. Never recover a database inside an adapter.

Update this guide and the binding reference when ownership, status, build or packaging behavior changes.
