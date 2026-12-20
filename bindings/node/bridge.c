#include "rattlesql.h"
#include <node_api.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

/* Rattle callbacks run on a different stack. Only the calling Node thread
 * may enter V8. Keep the reader blocked until each borrowed slice is copied. */
enum event { READING, COLUMNS, ROW, DIAGNOSTIC, DONE };
struct reader {
    pthread_mutex_t lock;
    pthread_cond_t changed;
    enum event event;
    const void *data;
    size_t count;
    int cancel, status;
    uint32_t kind;
    uint8_t *source, *sql;
    int64_t *params;
    size_t source_len, sql_len, param_count;
};

static int32_t deliver(struct reader *r, enum event event, const void *data, size_t count) {
    pthread_mutex_lock(&r->lock);
    r->event = event;
    r->data = data;
    r->count = count;
    pthread_cond_signal(&r->changed);
    while (r->event != READING) pthread_cond_wait(&r->changed, &r->lock);
    int cancel = r->cancel;
    pthread_mutex_unlock(&r->lock);
    return cancel;
}

static int32_t columns(uintptr_t user, const rsql_field *data, size_t count) {
    return deliver((struct reader *)user, COLUMNS, data, count);
}

static int32_t row(uintptr_t user, const rsql_field *data, size_t count) {
    return deliver((struct reader *)user, ROW, data, count);
}

static void diagnostic(uintptr_t user, const uint8_t *data, size_t count) {
    deliver((struct reader *)user, DIAGNOSTIC, data, count);
}

static void *execute(void *context) {
    struct reader *r = context;
    int status = rattlesql_select_v0(r->kind, r->source, r->source_len, r->sql, r->sql_len,
                                     r->params, r->param_count, (uintptr_t)r, columns, row, diagnostic);
    pthread_mutex_lock(&r->lock);
    r->status = status;
    r->event = DONE;
    pthread_cond_signal(&r->changed);
    pthread_mutex_unlock(&r->lock);
    return NULL;
}

static napi_status copy_field(napi_env env, const rsql_field *f, napi_value *value) {
    switch (f->tag) {
        case RSQL_NULL: return napi_get_null(env, value);
        case RSQL_INTEGER: return napi_create_bigint_int64(env, f->integer, value);
        case RSQL_REAL: return napi_create_double(env, f->real, value);
        case RSQL_TEXT: return napi_create_string_utf8(env, (const char *)f->data, f->len, value);
        case RSQL_BLOB: return napi_create_buffer_copy(env, f->len, f->data, NULL, value);
        default: return napi_invalid_arg;
    }
}

static napi_status receive(napi_env env, struct reader *r, napi_value handler) {
    napi_value value, array, receiver, result, stop;
    if (r->event == DIAGNOSTIC) {
        if (napi_create_string_utf8(env, r->data, r->count, &value) != napi_ok ||
            napi_create_error(env, NULL, value, &result) != napi_ok) return napi_generic_failure;
        return napi_throw(env, result);
    }
    if (r->count > UINT32_MAX || napi_create_array_with_length(env, r->count, &array) != napi_ok)
        return napi_generic_failure;
    const rsql_field *fields = r->data;
    for (size_t i = 0; i < r->count; i++) {
        if (copy_field(env, &fields[i], &value) != napi_ok ||
            napi_set_element(env, array, (uint32_t)i, value) != napi_ok) return napi_generic_failure;
    }
    bool cancel = false;
    if (napi_get_undefined(env, &receiver) != napi_ok ||
        napi_call_function(env, receiver, handler, 1, &array, &result) != napi_ok ||
        napi_get_boolean(env, false, &stop) != napi_ok ||
        napi_strict_equals(env, result, stop, &cancel) != napi_ok) return napi_generic_failure;
    r->cancel = cancel;
    return napi_ok;
}

/* A callback can detach a JS array. Own all native inputs until join. */
static void *copy_input(napi_env env, napi_value input, napi_typedarray_type want, size_t *count) {
    napi_typedarray_type type;
    void *data;
    if (napi_get_typedarray_info(env, input, &type, count, &data, NULL, NULL) != napi_ok || type != want)
        return NULL;
    size_t width = type == napi_bigint64_array ? sizeof(int64_t) : 1;
    if (*count > SIZE_MAX / width) return NULL;
    size_t bytes = *count * width;
    void *copy = malloc(bytes ? bytes : 1);
    if (copy && bytes) memcpy(copy, data, bytes);
    return copy;
}

static napi_value select_rows(napi_env env, napi_callback_info info) {
    size_t argc = 6;
    napi_value argv[6], result = NULL;
    bool image, pending = false;
    if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok || argc != 6 ||
        napi_get_value_bool(env, argv[0], &image) != napi_ok) {
        napi_throw_type_error(env, NULL, "invalid query arguments");
        return NULL;
    }
    struct reader r = {.lock = PTHREAD_MUTEX_INITIALIZER, .changed = PTHREAD_COND_INITIALIZER,
                       .kind = image ? RSQL_IMAGE : RSQL_PATH};
    r.source = copy_input(env, argv[1], napi_uint8_array, &r.source_len);
    r.sql = copy_input(env, argv[2], napi_uint8_array, &r.sql_len);
    r.params = copy_input(env, argv[3], napi_bigint64_array, &r.param_count);
    pthread_t thread;
    if (!r.source || !r.sql || !r.params || pthread_create(&thread, NULL, execute, &r)) {
        napi_throw_error(env, NULL, "cannot start reader");
        goto cleanup;
    }
    pthread_mutex_lock(&r.lock);
    for (;;) {
        while (r.event == READING) pthread_cond_wait(&r.changed, &r.lock);
        if (r.event == DONE) break;
        napi_handle_scope scope;
        napi_status status = napi_open_handle_scope(env, &scope);
        if (status == napi_ok) {
            status = receive(env, &r, r.event == COLUMNS ? argv[4] : argv[5]);
            napi_close_handle_scope(env, scope);
        }
        if (status != napi_ok) {
            r.cancel = 1;
            napi_is_exception_pending(env, &pending);
            if (!pending) napi_throw_error(env, NULL, "cannot deliver result");
        }
        r.data = NULL;
        r.event = READING;
        pthread_cond_signal(&r.changed);
    }
    pthread_mutex_unlock(&r.lock);
    pthread_join(thread, NULL);
    napi_is_exception_pending(env, &pending);
    if (!pending) {
        if (r.status == RSQL_ERROR) napi_throw_error(env, NULL, "query failed");
        else napi_get_boolean(env, r.status == RSQL_OK, &result);
    }
cleanup:
    free(r.source);
    free(r.sql);
    free(r.params);
    pthread_mutex_destroy(&r.lock);
    pthread_cond_destroy(&r.changed);
    return result;
}

NAPI_MODULE_INIT() {
    (void)exports;
    napi_value select;
    if (napi_create_function(env, "select", NAPI_AUTO_LENGTH, select_rows, NULL, &select) != napi_ok)
        return NULL;
    return select;
}
