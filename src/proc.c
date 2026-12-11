#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "proc.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

void argv_free(argvec *a)
{
    for (size_t i = 0; i < a->argc; ++i)
        free(a->argv[i]);
    free(a->argv);
    *a = (argvec){0};
}

int argv_split(const char *cmd, argvec *args, char *err, size_t cap)
{
    *args = (argvec){0};
    while (*cmd) {
        while (isspace((unsigned char)*cmd))
            ++cmd;
        if (!*cmd)
            break;
        sbuf word = {0};
        char quote = 0;
        while (*cmd && (quote || !isspace((unsigned char)*cmd))) {
            char c = *cmd++;
            if (quote && c == quote)
                quote = 0;
            else if (!quote && (c == '\'' || c == '"'))
                quote = c;
            else if (c == '\\' && *cmd && (!quote || (quote == '"' && (*cmd == '"' || *cmd == '\\'))))
                sb_putc(&word, *cmd++);
            else
                sb_putc(&word, c);
        }
        if (quote) {
            sb_free(&word);
            argv_free(args);
            snprintf(err, cap, "unclosed quote in command");
            return -1;
        }
        args->argv = xrealloc(args->argv, (args->argc + 2) * sizeof *args->argv);
        args->argv[args->argc++] = sb_take(&word);
        args->argv[args->argc] = NULL;
    }
    if (!args->argc || !*args->argv[0]) {
        argv_free(args);
        snprintf(err, cap, "empty command");
        return -1;
    }
    return 0;
}

int argv_has(const argvec *a, const char *key)
{
    for (size_t i = 0; i < a->argc; ++i)
        if (strstr(a->argv[i], key))
            return 1;
    return 0;
}
/*
 * Substitution happens after the command template has been split. Spaces in a model path
 * or prompt therefore remain inside the argument containing the placeholder.
 */
void argv_subst(argvec *a, const char *name, const char *value)
{
    sbuf key = {0};
    sb_printf(&key, "{%s}", name);
    for (size_t i = 0; i < a->argc; ++i) {
        const char *start = a->argv[i], *match = strstr(start, key.s);
        if (!match)
            continue;
        sbuf word = {0};
        do {
            sb_append(&word, start, (size_t)(match - start));
            sb_puts(&word, value);
            start = match + key.len;
        } while ((match = strstr(start, key.s)));
        sb_puts(&word, start);
        free(a->argv[i]);
        a->argv[i] = sb_take(&word);
    }
    sb_free(&key);
}

static int executable(const char *path)
{
    struct stat st;
    return !stat(path, &st) && S_ISREG(st.st_mode) && !access(path, X_OK);
}
int prog_on_path(const char *prog)
{
    if (!prog || !*prog)
        return 0;
    if (strchr(prog, '/'))
        return executable(prog);
    const char *path = getenv("PATH");
    if (!path)
        path = "/usr/bin:/bin";
    while (path) {
        const char *end = strchr(path, ':');
        size_t n = end ? (size_t)(end - path) : strlen(path);
        sbuf file = {0};
        if (n) {
            sb_append(&file, path, n);
            sb_putc(&file, '/');
        }
        sb_puts(&file, prog);
        int ok = executable(file.s);
        sb_free(&file);
        if (ok)
            return 1;
        path = end ? end + 1 : NULL;
    }
    return 0;
}

static char **child_env(const char *const extra[])
{
    size_t n = 0, m = 0, used = 0;
    while (environ[n])
        ++n;
    while (extra && extra[m])
        ++m;
    char **env = xcalloc(n + m + 1, sizeof *env);
    for (size_t i = 0; i < n; ++i) {
        size_t key = strcspn(environ[i], "=");
        int replaced = 0;
        for (size_t j = 0; j < m; ++j)
            if (strcspn(extra[j], "=") == key && !strncmp(extra[j], environ[i], key))
                replaced = 1;
        if (!replaced)
            env[used++] = environ[i];
    }
    for (size_t i = 0; i < m; ++i)
        env[used++] = (char *)extra[i];
    return env;
}

/* The child receives exactly its three redirected streams. All environment
 * construction happens before spawning, including when called from MCP workers. */
static pid_t launch(char *const argv[], const char *const extra[], int io[3], int detached, char *err,
                    size_t cap)
{
    posix_spawnattr_t attr;
    posix_spawn_file_actions_t files;
    int rc = posix_spawnattr_init(&attr);
    if (rc)
        goto fail;
    rc = posix_spawn_file_actions_init(&files);
    if (rc) {
        posix_spawnattr_destroy(&attr);
        goto fail;
    }
    short flags = POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_SETSIGDEF;
#ifdef POSIX_SPAWN_SETSID
    if (detached)
        flags = POSIX_SPAWN_SETSID | POSIX_SPAWN_SETSIGDEF;
#endif
#ifdef __APPLE__
    flags |= POSIX_SPAWN_CLOEXEC_DEFAULT;
#endif
    sigset_t defaults;
    sigemptyset(&defaults);
    sigaddset(&defaults, SIGPIPE);
    rc = posix_spawnattr_setsigdefault(&attr, &defaults);
    if (!rc)
        rc = posix_spawnattr_setflags(&attr, flags);
    if (!rc && (flags & POSIX_SPAWN_SETPGROUP))
        rc = posix_spawnattr_setpgroup(&attr, 0);
    for (int i = 0; !rc && i < 3; ++i)
        rc = posix_spawn_file_actions_adddup2(&files, io[i], i);
#ifdef __linux__
    if (!rc)
        rc = posix_spawn_file_actions_addclosefrom_np(&files, 3);
#endif
    pid_t pid = -1;
    char **env = child_env(extra);
    if (!rc)
        rc = posix_spawnp(&pid, argv[0], &files, &attr, argv, env);
    free(env);
    posix_spawn_file_actions_destroy(&files);
    posix_spawnattr_destroy(&attr);
    if (!rc)
        return pid;
fail:
    snprintf(err, cap, "cannot start %s: %s", argv[0], strerror(rc));
    return -1;
}

static void release(int *fd)
{
    if (*fd >= 0)
        close(*fd);
    *fd = -1;
}

int proc_run(char *const argv[], const char *const extra[], const char *input, size_t length, int seconds,
             size_t limit, sbuf *out, sbuf *diag, int *code, int *timeout, char *err, size_t cap)
{
    int child[3] = {-1, -1, -1}, rc = -1;
    struct pollfd stream[3] = {{-1, POLLOUT, 0}, {-1, POLLIN, 0}, {-1, POLLIN, 0}};
    *code = -1;
    *timeout = 0;
    for (int i = 0; i < 3; ++i) {
        int pair[2];
        if (pipe(pair)) {
            snprintf(err, cap, "pipe: %s", strerror(errno));
            goto cleanup;
        }
        child[i] = pair[i != 0];
        stream[i].fd = pair[i == 0];
        if (fcntl(stream[i].fd, F_SETFL, O_NONBLOCK) < 0) {
            snprintf(err, cap, "fcntl: %s", strerror(errno));
            goto cleanup;
        }
    }
    pid_t pid = launch(argv, extra, child, 0, err, cap);
    if (pid < 0)
        goto cleanup;
    for (int i = 0; i < 3; ++i)
        release(&child[i]);
    if (!input || !length)
        release(&stream[0].fd);
    long long deadline = now_ms() + 1000LL * seconds;
    /*
     * Poll the input and both output pipes together so a child writing diagnostics can
     * still make progress while it consumes its input. Continue draining output after the
     * capture buffers reach their limits.
     */
    size_t sent = 0;
    int status = 0;
    for (;;) {
        int open = stream[0].fd >= 0 || stream[1].fd >= 0 || stream[2].fd >= 0;
        if (!open) {
            pid_t waited = waitpid(pid, &status, WNOHANG);
            if (waited == pid) {
                *code = WIFEXITED(status) ? WEXITSTATUS(status) : -1;
                rc = 0;
                break;
            }
            if (waited < 0 && errno != EINTR) {
                snprintf(err, cap, "waitpid: %s", strerror(errno));
                break;
            }
        }
        long long left = deadline - now_ms();
        if (left <= 0) {
            *timeout = 1;
            rc = 0;
        } else {
            int interval = open ? 1000 : 10;
            int result = poll(stream, 3, (int)(left < interval ? left : interval));
            if (result < 0 && errno == EINTR)
                continue;
            if (result >= 0) {
                if (stream[0].revents) {
                    ssize_t n = write(stream[0].fd, input + sent, length - sent);
                    if (n > 0)
                        sent += (size_t)n;
                    if (sent == length || (n < 0 && errno != EINTR && errno != EAGAIN))
                        release(&stream[0].fd);
                }
                for (int i = 1; i < 3; ++i)
                    if (stream[i].revents) {
                        char block[8192];
                        ssize_t n = read(stream[i].fd, block, sizeof block);
                        if (n > 0) {
                            sbuf *dest = i == 1 ? out : diag;
                            size_t room = limit - dest->len;
                            sb_append(dest, block, (size_t)n < room ? (size_t)n : room);
                        } else if (!n || (errno != EINTR && errno != EAGAIN))
                            release(&stream[i].fd);
                    }
                continue;
            }
            snprintf(err, cap, "poll: %s", strerror(errno));
        }
        kill(-pid, SIGKILL);
        while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {
        }
        break;
    }
cleanup:
    for (int i = 0; i < 3; ++i) {
        release(&child[i]);
        release(&stream[i].fd);
    }
    return rc;
}

pid_t proc_spawn_detached(char *const argv[], const char *log, char *err, size_t cap)
{
    int input = open("/dev/null", O_RDONLY);
    int output = open(log ? log : "/dev/null", O_WRONLY | O_CREAT | O_APPEND, 0600);
    pid_t pid = -1;
    if (input < 0 || output < 0)
        snprintf(err, cap, "engine streams: %s", strerror(errno));
    else {
        int streams[] = {input, output, output};
        pid = launch(argv, NULL, streams, 1, err, cap);
    }
    release(&input);
    release(&output);
    return pid;
}
