#ifndef RATTLESQL_H
#define RATTLESQL_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Experimental ABI v0. All slices use byte lengths except params and fields,
 * which use element counts. Inputs must stay valid and unchanged through the call.
 * A zero-length input may be NULL. Output slices are borrowed only for the
 * callback. Copy retained values. Never free a pointer owned by the engine. */
enum { RSQL_NULL = 0, RSQL_INTEGER = 1, RSQL_REAL = 2, RSQL_TEXT = 3, RSQL_BLOB = 4 };
enum { RSQL_OK = 0, RSQL_ERROR = 1, RSQL_CANCELLED = 2 };

typedef struct {
    uint32_t tag;
    int64_t integer;
    double real;
    const uint8_t *data;
    size_t len;
} rsql_field;

typedef int32_t (*rsql_row_fn)(uintptr_t context, const rsql_field *fields, size_t count);
typedef void (*rsql_error_fn)(uintptr_t context, const uint8_t *message, size_t len);

/* A nonzero on_row result requests cancellation. on_error may be NULL.
 * Never unwind or longjmp through a callback. A late error can follow rows.
 * The path and SQL are UTF-8. The snapshot must remain closed and unchanged. */
int32_t rattlesql_query_v0(const uint8_t *path, size_t path_len,
                           const uint8_t *sql, size_t sql_len,
                           const int64_t *params, size_t count,
                           uintptr_t context, rsql_row_fn on_row, rsql_error_fn on_error);

/* The caller must supply a complete, consistent SQLite snapshot. The engine
 * copies image_len bytes per call. It cannot check for a journal or WAL.
 * The SQL, parameters and callback rules are the same as for a path. */
int32_t rattlesql_query_image_v0(const uint8_t *image, size_t image_len,
                                 const uint8_t *sql, size_t sql_len,
                                 const int64_t *params, size_t count,
                                 uintptr_t context, rsql_row_fn on_row, rsql_error_fn on_error);

/* After successful preparation, on_columns (if present) receives one row
 * of RSQL_TEXT names before execution, even for an empty result. The same
 * borrowing and cancellation rules apply. on_row is still required. */
enum { RSQL_PATH = 0, RSQL_IMAGE = 1 };
int32_t rattlesql_select_v0(uint32_t kind, const uint8_t *source, size_t source_len,
                            const uint8_t *sql, size_t sql_len,
                            const int64_t *params, size_t count, uintptr_t context,
                            rsql_row_fn on_columns, rsql_row_fn on_row, rsql_error_fn on_error);

/* Bind one parameter per ? in SQL order. RSQL_INTEGER uses integer.
 * RSQL_TEXT (UTF-8) and RSQL_BLOB use offset and len in the shared payload.
 * Both may contain zero bytes. RSQL_NULL ignores all three fields.
 * REAL and unknown tags are rejected. Callback rules match select_v0. */
typedef struct {
    uint64_t tag;
    int64_t integer;
    size_t offset;
    size_t len;
} rsql_parameter;

int32_t rattlesql_select_typed_v0(uint32_t kind, const uint8_t *source, size_t source_len,
                                  const uint8_t *sql, size_t sql_len,
                                  const rsql_parameter *params, size_t count,
                                  const uint8_t *payload, size_t payload_len,
                                  uintptr_t context, rsql_row_fn on_columns,
                                  rsql_row_fn on_row, rsql_error_fn on_error);

/* Same inputs and statuses as select_typed_v0. The optional diagnostic
 * also receives the phase of the failure. Cancellation has no diagnostic.
 * The message is borrowed only through the return of the callback. */
enum { RSQL_ARGUMENT = 1, RSQL_OPEN = 2, RSQL_SQL = 3, RSQL_BIND = 4, RSQL_READ = 5 };
typedef void (*rsql_diagnostic_fn)(uintptr_t context, uint32_t code,
                                   const uint8_t *message, size_t len);

/* Pass 0 and NULL to disable progress. Otherwise, after each positive
 * multiple of every visits, on_progress runs before the next data page
 * or overflow link. The schema is excluded. Nonzero cancels the scan. */
typedef int32_t (*rsql_progress_fn)(uintptr_t context, size_t visited);

int32_t rattlesql_select_v1(uint32_t kind, const uint8_t *source, size_t source_len,
                           const uint8_t *sql, size_t sql_len,
                           const rsql_parameter *params, size_t count,
                           const uint8_t *payload, size_t payload_len,
                           uintptr_t context, rsql_row_fn on_columns,
                           rsql_row_fn on_row, rsql_diagnostic_fn on_error,
                           size_t every, rsql_progress_fn on_progress);

#ifdef __cplusplus
}
#endif
#endif
