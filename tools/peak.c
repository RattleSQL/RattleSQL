// Linux wait4 reports the peak resident set in KiB. Fork from this small
// launcher so the Python fixture generator's address space isn't counted.
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    pid_t pid = fork();
    if (pid == -1) { perror("fork"); return 2; }
    if (!pid) {
        execv(argv[1], &argv[1]);
        perror("execv");
        _exit(127);
    }
    int status;
    struct rusage usage;
    if (wait4(pid, &status, 0, &usage) == -1) { perror("wait4"); return 2; }
    if (!WIFEXITED(status) || WEXITSTATUS(status)) return 1;
    fprintf(stderr, "peak_kib=%ld\n", usage.ru_maxrss);
    return 0;
}
