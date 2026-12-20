/* Look up a moon by name in a closed SQLite snapshot. */
#include <rattlesql.h>
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

static int32_t show(uintptr_t context, const rsql_field *row, size_t count) {
    (void)context;
    if (count != 2 || row[0].tag != RSQL_INTEGER || row[1].tag != RSQL_TEXT) {
        fputs("Expected an integer id and a text planet\n", stderr);
        return 1;
    }
    if (printf("%" PRId64 "\t", row[0].integer) < 0) return 1;
    if (fwrite(row[1].data, 1, row[1].len, stdout) != row[1].len) return 1;
    return putchar('\n') == EOF;
}

static void error_message(uintptr_t context, uint32_t code, const uint8_t *text, size_t len) {
    (void)context;
    fprintf(stderr, "RattleSQL error %" PRIu32 " — ", code);
    fwrite(text, 1, len, stderr);
    fputc('\n', stderr);
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fputs("Usage: lookup snapshot.db name\n", stderr);
        return 2;
    }
    const char sql[] = "SELECT id, planet FROM moons WHERE name=? ORDER BY id";
    const size_t len = strlen(argv[2]);
    const rsql_parameter name = {RSQL_TEXT, 0, 0, len};
    int32_t status = rattlesql_select_v1(
        RSQL_PATH, (const uint8_t *)argv[1], strlen(argv[1]),
        (const uint8_t *)sql, sizeof sql - 1, &name, 1, (const uint8_t *)argv[2], len,
        0, NULL, show, error_message, 0, NULL);
    return status == RSQL_OK && fflush(stdout) == 0 ? 0 : 1;
}
