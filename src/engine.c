#define _POSIX_C_SOURCE 200809L
#include "engine.h"
#include "http.h"
#include "proc.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <libproc.h>
#endif

void expand_home(const char *in, char *out, size_t cap)
{
    const char *home = getenv("HOME");
    if (*in == '~' && (!in[1] || in[1] == '/') && home)
        snprintf(out, cap, "%s%s", home, in + 1);
    else
        snprintf(out, cap, "%s", in);
}

const char *model_kind_name(int kind)
{
    return kind == MODEL_MLX ? "mlx" : kind == MODEL_GGUF ? "gguf" : "unknown";
}
static const char *basename_of(const char *name)
{
    const char *slash = strrchr(name, '/');
    return slash ? slash + 1 : name;
}
static int suffix(const char *s, const char *tail)
{
    size_t a = strlen(s), b = strlen(tail);
    return a >= b && !strcasecmp(s + a - b, tail);
}
static int contains(const char *s, const char *part)
{
    size_t n = strlen(part);
    while (*s) {
        if (!strncasecmp(s, part, n))
            return 1;
        ++s;
    }
    return !n;
}
static int join(char path[PATH_MAX], const char *dir, const char *name)
{
    return snprintf(path, PATH_MAX, "%s/%s", dir, name) < PATH_MAX;
}

static long long weights(const char *dir)
{
    char path[PATH_MAX];
    struct stat st;
    if (!join(path, dir, "config.json") || stat(path, &st) || !S_ISREG(st.st_mode))
        return -1;
    DIR *d = opendir(dir);
    if (!d)
        return -1;
    long long size = -1;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (suffix(e->d_name, ".safetensors") && join(path, dir, e->d_name) && !stat(path, &st) &&
            S_ISREG(st.st_mode)) {
            if (size < 0)
                size = 0;
            size += st.st_size;
        }
    }
    closedir(d);
    return size;
}

/*
 * An MLX directory needs both config.json and weight data. For split GGUF models,
 * discovery lists the first shard as the loadable entry and skips later shards and
 * projection files.
 */
static int classify(const char *path, model_info *m)
{
    struct stat st;
    if (stat(path, &st))
        return 0;
    if (S_ISDIR(st.st_mode)) {
        m->size = weights(path);
        m->kind = MODEL_MLX;
        return m->size >= 0;
    }
    const char *name = basename_of(path);
    if (!S_ISREG(st.st_mode) || !suffix(name, ".gguf") || contains(name, "mmproj"))
        return 0;
    const char *of = strstr(name, "-of-");
    if (of && of - name >= 6 && of[-6] == '-' && strspn(of - 5, "0123456789") == 5 &&
        strncmp(of - 5, "00001", 5))
        return 0;
    m->kind = MODEL_GGUF;
    m->size = st.st_size;
    return 1;
}

static int scan(model_list *list, const char *dir, size_t prefix, int depth)
{
    DIR *d = opendir(dir);
    if (!d)
        return -1;
    struct dirent *e;
    while (list->n < 1024 && (e = readdir(d))) {
        if (*e->d_name == '.')
            continue;
        char path[PATH_MAX];
        if (!join(path, dir, e->d_name))
            continue;
        model_info m = {0};
        if (classify(path, &m)) {
            m.path = xstrdup(path);
            m.name = xstrdup(path + prefix);
            list->v = xrealloc(list->v, (list->n + 1) * sizeof m);
            list->v[list->n++] = m;
        } else if (depth < 4) {
            struct stat st;
            if (!stat(path, &st) && S_ISDIR(st.st_mode))
                scan(list, path, prefix, depth + 1);
        }
    }
    closedir(d);
    return 0;
}
static int by_name(const void *a, const void *b)
{
    return strcmp(((const model_info *)a)->name, ((const model_info *)b)->name);
}
int models_scan(const config *c, model_list *list, char *err, size_t cap)
{
    *list = (model_list){0};
    char expanded[PATH_MAX], dir[PATH_MAX];
    expand_home(c->models_dir, expanded, sizeof expanded);
    if (!realpath(expanded, dir) || scan(list, dir, strlen(dir) + 1, 0)) {
        snprintf(err, cap, "cannot scan models_dir %s: %s", expanded, strerror(errno));
        return -1;
    }
    if (list->n > 1)
        qsort(list->v, list->n, sizeof *list->v, by_name);
    return 0;
}

void model_info_free(model_info *m)
{
    free(m->path);
    free(m->name);
    *m = (model_info){0};
}
void models_free(model_list *list)
{
    for (size_t i = 0; i < list->n; ++i)
        model_info_free(&list->v[i]);
    free(list->v);
    *list = (model_list){0};
}
model_info *models_match(model_list list, const char *want, char *err, size_t cap)
{
    if (cap)
        *err = 0;
    if (*want == '/') {
        for (size_t i = 0; i < list.n; ++i)
            if (!strcmp(want, list.v[i].path))
                return &list.v[i];
        return NULL;
    }
    /*
     * Track ties only at the strongest rank seen so far. A later exact match can resolve
     * an earlier substring tie. With an empty selector, the sorted list supplies the
     * default.
     */
    int best = 4;
    size_t selected = 0, tied = 0;
    for (size_t i = 0; i < list.n; ++i) {
        const char *name = list.v[i].name, *base = basename_of(name);
        int rank = 4;
        if (!*want || !strcmp(want, name))
            rank = 0;
        else if (str_ieq(base, want) || (suffix(base, ".gguf") && strlen(base) == strlen(want) + 5 &&
                                         !strncasecmp(base, want, strlen(want))))
            rank = 1;
        else if (contains(name, want))
            rank = 2;
        if (rank < best) {
            best = rank;
            selected = tied = i;
            if (rank == 0)
                break;
        } else if (rank == best && rank < 4 && tied == selected) {
            tied = i;
        }
    }
    if (tied != selected) {
        snprintf(err, cap, "ambiguous model '%s': matches '%s' and '%s'; use an exact model name",
                 want, list.v[selected].name, list.v[tied].name);
        return NULL;
    }
    return best < 4 ? &list.v[selected] : NULL;
}

int models_resolve(const config *c, const char *want, model_info *m, char *err, size_t cap)
{
    *m = (model_info){0};
    if (!want)
        want = "";
    if (*want == '/') {
        if (!classify(want, m)) {
            snprintf(err, cap, "unsupported model path: %s", want);
            return -1;
        }
        m->path = xstrdup(want);
        m->name = xstrdup(basename_of(want));
        return 0;
    }
    model_list list;
    if (models_scan(c, &list, err, cap))
        return -1;
    model_info *selected = models_match(list, want, err, cap);
    if (selected) {
        *m = *selected;
        *selected = (model_info){0};
    } else if (cap && !*err)
        snprintf(err, cap, "no model matching '%s' in %s", want, c->models_dir);
    models_free(&list);
    return m->path ? 0 : -1;
}

/* The lock covers model selection, launch, and the complete inference request.
 * Independent CLI and MCP processes therefore cannot switch a model in use. */
typedef struct {
    int fd;
    char state[PATH_MAX], log[PATH_MAX];
} lease;
typedef struct {
    pid_t pid;
    unsigned long long birth;
    int kind;
    char path[PATH_MAX];
} record;
static record owned;

static void pause_ms(int ms)
{
    struct timespec t = {ms / 1000, (ms % 1000) * 1000000L};
    nanosleep(&t, NULL);
}

/* A zero timeout takes an immediate status snapshot. Administrative operations
 * use a negative timeout to wait for the current owner to finish. */
static int acquire(const config *c, lease *l, int timeout, char *err, size_t cap)
{
    char cache[PATH_MAX], dir[PATH_MAX], filename[80], lock[PATH_MAX];
    const char *home = getenv("HOME");
    if (!home || !*home) {
        snprintf(err, cap, "HOME is required for the managed engine");
        return -1;
    }
    if (!join(cache, home, ".cache") || !join(dir, cache, "hybrid-llms"))
        goto too_long;
    if ((mkdir(cache, 0700) && errno != EEXIST) || (mkdir(dir, 0700) && errno != EEXIST))
        goto failure;
    snprintf(filename, sizeof filename, "engine-%d.lock", c->engine_port);
    if (!join(lock, dir, filename))
        goto too_long;
    snprintf(filename, sizeof filename, "engine-%d.state", c->engine_port);
    if (!join(l->state, dir, filename))
        goto too_long;
    snprintf(filename, sizeof filename, "engine-%d.log", c->engine_port);
    if (!join(l->log, dir, filename))
        goto too_long;
    l->fd = open(lock, O_CREAT | O_RDWR | O_CLOEXEC, 0600);
    if (l->fd < 0)
        goto failure;
    long long deadline = now_ms() + 1000LL * timeout;
    while (flock(l->fd, LOCK_EX | (timeout >= 0 ? LOCK_NB : 0))) {
        int saved = errno;
        if (saved != EINTR && saved != EWOULDBLOCK) {
            close(l->fd);
            errno = saved;
            goto failure;
        }
        if (timeout >= 0 && now_ms() >= deadline) {
            close(l->fd);
            snprintf(err, cap, "managed engine on port %d is busy (waited %d seconds)", c->engine_port, timeout);
            return 1;
        }
        if (saved == EWOULDBLOCK)
            pause_ms(50);
    }
    return 0;
too_long:
    errno = ENAMETOOLONG;
failure:
    snprintf(err, cap, "engine lock: %s", strerror(errno));
    return -1;
}

/*
 * The state file can outlive the engine process and the OS can reuse its PID. Pair the PID
 * with its kernel-reported start time before reusing or stopping a recorded engine.
 */
static unsigned long long birth(pid_t pid)
{
#ifdef __APPLE__
    struct proc_bsdinfo p;
    if (proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &p, sizeof p) != (int)sizeof p)
        return 0;
    return p.pbi_start_tvsec * 1000000ULL + p.pbi_start_tvusec;
#else
    char path[64], line[8192];
    snprintf(path, sizeof path, "/proc/%ld/stat", (long)pid);
    FILE *f = fopen(path, "r");
    if (!f)
        return 0;
    char *end = fgets(line, sizeof line, f) ? strrchr(line, ')') : NULL;
    fclose(f);
    if (!end)
        return 0;
    char *save = NULL, *token = strtok_r(end + 1, " ", &save);
    for (int field = 3; field < 22 && token; ++field)
        token = strtok_r(NULL, " ", &save);
    return token ? strtoull(token, NULL, 10) : 0;
#endif
}

static int live(const record *r)
{
    if (r->pid <= 1 || !r->birth || waitpid(r->pid, NULL, WNOHANG) == r->pid)
        return 0;
    return birth(r->pid) == r->birth;
}
static record load(const lease *l)
{
    record r = {0};
    FILE *f = fopen(l->state, "r");
    if (f) {
        long pid;
        if (fscanf(f, "hybrid-2 %ld %llu %d\n", &pid, &r.birth, &r.kind) == 3 && pid > 1 && pid <= INT_MAX &&
            fgets(r.path, sizeof r.path, f)) {
            r.pid = (pid_t)pid;
            r.path[strcspn(r.path, "\n")] = 0;
        }
        fclose(f);
    }
    return r;
}
static int save(const lease *l, const record *r)
{
    char path[PATH_MAX];
    if (snprintf(path, sizeof path, "%s.XXXXXX", l->state) >= (int)sizeof path)
        return -1;
    int fd = mkstemp(path);
    if (fd < 0)
        return -1;
    int ok = dprintf(fd, "hybrid-2 %ld %llu %d\n%s\n", (long)r->pid, r->birth, r->kind, r->path) >= 0;
    if (close(fd) || !ok || rename(path, l->state)) {
        unlink(path);
        return -1;
    }
    return 0;
}
static void stop(const record *r)
{
    if (!live(r))
        return;
    kill(r->pid, SIGTERM);
    for (int i = 0; i < 50 && live(r); ++i)
        pause_ms(100);
    if (live(r))
        kill(r->pid, SIGKILL);
    if (owned.pid == r->pid && owned.birth == r->birth)
        owned = (record){0};
}
static int probe(const config *c, int kind)
{
    char url[128], err[128];
    snprintf(url, sizeof url, "http://127.0.0.1:%d%s", c->engine_port,
             kind == MODEL_MLX ? "/v1/models" : "/health");
    int status;
    sbuf body = {0};
    http_request("GET", url, NULL, NULL, 0, 2, &status, &body, err, sizeof err);
    sb_free(&body);
    return status;
}

static int start(const config *c, const model_info *m, lease *l, record *r, char *err, size_t cap)
{
    argvec args;
    if (argv_split(m->kind == MODEL_MLX ? c->mlx_cmd : c->llama_cmd, &args, err, cap))
        return -1;
    char port[16], ctx[24];
    snprintf(port, sizeof port, "%d", c->engine_port);
    snprintf(ctx, sizeof ctx, "%d", c->engine_ctx);
    argv_subst(&args, "port", port);
    argv_subst(&args, "ctx", ctx);
    argv_subst(&args, "name", basename_of(m->name));
    argv_subst(&args, "model", m->path);
    pid_t pid = proc_spawn_detached(args.argv, l->log, err, cap);
    argv_free(&args);
    if (pid < 0)
        return -1;
    *r = (record){.pid = pid, .kind = m->kind, .birth = birth(pid)};
    snprintf(r->path, sizeof r->path, "%s", m->path);
    if (!r->birth || save(l, r)) {
        kill(pid, SIGKILL);
        while (waitpid(pid, NULL, 0) < 0 && errno == EINTR) {
        }
        snprintf(err, cap, "cannot record engine identity");
        return -1;
    }
    owned = *r;
    return 0;
}

int engine_acquire(const config *c, const model_info *m, char *url, size_t url_cap, char *field,
                   size_t field_cap, char *err, size_t cap)
{
    lease l;
    if (acquire(c, &l, c->local_timeout, err, cap))
        return -1;
    record r = load(&l);
    if (!live(&r) || strcmp(m->path, r.path) || r.kind != m->kind) {
        if (live(&r))
            stop(&r);
        if (probe(c, m->kind)) {
            snprintf(err, cap, "another service occupies engine port %d", c->engine_port);
            goto fail;
        }
        if (start(c, m, &l, &r, err, cap))
            goto fail;
    }
    long long deadline = now_ms() + 1000LL * c->engine_load_timeout;
    while (live(&r) && now_ms() < deadline) {
        if (probe(c, r.kind) == 200) {
            snprintf(url, url_cap, "http://127.0.0.1:%d", c->engine_port);
            snprintf(field, field_cap, "%s", r.kind == MODEL_MLX ? m->path : basename_of(m->path));
            return l.fd;
        }
        pause_ms(100);
    }
    stop(&r);
    unlink(l.state);
    snprintf(err, cap, "engine failed to become ready; see %s", l.log);
fail:
    close(l.fd);
    return -1;
}
int engine_ensure(const config *c, const model_info *m, char *url, size_t size, char *model, size_t msize,
                  char *err, size_t cap)
{
    int fd = engine_acquire(c, m, url, size, model, msize, err, cap);
    if (fd < 0)
        return -1;
    close(fd);
    return 0;
}

int engine_stop(const config *c, char *err, size_t cap)
{
    lease l;
    if (acquire(c, &l, -1, err, cap))
        return -1;
    record r = load(&l);
    if (!r.pid && !access(l.state, F_OK)) {
        snprintf(err, cap, "cannot verify engine identity in existing state file");
        close(l.fd);
        return -1;
    }
    stop(&r);
    unlink(l.state);
    close(l.fd);
    return 0;
}

void engine_shutdown_owned(const config *c)
{
    if (c->engine_keep_alive || !owned.pid)
        return;
    char err[256];
    lease l;
    if (acquire(c, &l, -1, err, sizeof err))
        return;
    record r = load(&l);
    if (r.pid == owned.pid && r.birth == owned.birth) {
        stop(&r);
        unlink(l.state);
    }
    close(l.fd);
}

json *engine_status_json(const config *c)
{
    json *status = json_new_obj();
    json_set_num(status, "port", c->engine_port);
    char err[256];
    lease l;
    int busy = acquire(c, &l, 0, err, sizeof err);
    if (busy < 0) {
        json_set_str(status, "error", err);
        return status;
    }
    json_set_bool(status, "busy", busy);
    /* Writers replace the state file atomically. Even during inference we can
     * read the recorded identity without probing or waiting for the engine. */
    record r = load(&l);
    int running = busy ? r.pid > 1 && r.birth && birth(r.pid) == r.birth : live(&r);
    json_set_bool(status, "running", running);
    if (running) {
        json_set_num(status, "pid", r.pid);
        json_set_str(status, "kind", model_kind_name(r.kind));
        json_set_str(status, "model_path", r.path);
        if (!busy)
            json_set_bool(status, "ready", probe(c, r.kind) == 200);
    }
    if (!busy)
        close(l.fd);
    return status;
}
