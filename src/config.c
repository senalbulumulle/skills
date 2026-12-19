#define _POSIX_C_SOURCE 200809L
#include "config.h"
#include "hybrid.h"

#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

enum format { TEXT, INTEGER, SIZE, REAL, SECRET };
typedef struct {
    const char *key, *initial;
    size_t offset, capacity;
    enum format type;
    long min, max;
} setting;

#define FIELD(key, def, type, min, max)                                                                      \
    {#key, def, offsetof(config, key), sizeof(((config *)0)->key), type, min, max}
#define STRING(key, def) FIELD(key, def, TEXT, 0, 0)
#define NUMBER(key, def, lo, hi) FIELD(key, #def, INTEGER, lo, hi)
#define FEATURE(key) {#key, "0", offsetof(config, features.key), sizeof(int), INTEGER, 0, 1}
/*
 * Each entry ties a key to its storage in config. Defaults, file settings and environment
 * overrides share the same conversion routine, and the field width bounds copies into
 * fixed-size strings.
 */
static const setting fields[] = {
    FEATURE(suggest_advanced_prompts),
    FEATURE(team_work_mode),
    {"team_work_max_rounds", "3", offsetof(config, features.team_work_max_rounds), sizeof(int), INTEGER, 1, 8},
    {"team_work_progress", "1", offsetof(config, features.team_work_progress), sizeof(int), INTEGER, 0, 1},
    {"team_work_local_model", "", offsetof(config, features.team_work_local_model), 512, TEXT, 0, 0},
    STRING(local_api, "managed"),
    STRING(local_model, ""),
    STRING(models_dir, "~/Documents/Models"),
    STRING(local_url, "http://127.0.0.1:11434"),
    FIELD(local_api_key, "", SECRET, 0, 0),
    STRING(llama_cmd, "llama-server -m {model} --host 127.0.0.1 --port {port} -c {ctx} --jinja"),
    STRING(mlx_cmd, "mlx_lm.server --model {model} --host 127.0.0.1 --port {port}"),
    NUMBER(engine_port, 8790, 1, 65535),
    NUMBER(engine_ctx, 8192, 256, 10000000),
    NUMBER(engine_load_timeout, 300, 1, 86400),
    NUMBER(engine_keep_alive, 1, 0, 1),
    NUMBER(local_timeout, 300, 1, 86400),
    FIELD(local_temperature, "-1", REAL, -1, 2),
    NUMBER(local_num_ctx, 0, 0, 10000000),
    NUMBER(strip_think, 1, 0, 1),
    STRING(default_cloud, "codex"),
    STRING(mcp_cloud, "host"),
    STRING(codex_cmd, "codex exec --skip-git-repo-check --ephemeral --sandbox read-only --color never "
                      "--output-last-message {out} -"),
    NUMBER(cloud_timeout, 600, 1, 86400),
    NUMBER(max_depth, 1, 0, 8),
    STRING(default_strategy, "auto"),
    NUMBER(cascade_threshold, 70, 0, 100),
    FIELD(compress_threshold, "12000", SIZE, 0, 1L << 30),
    FIELD(chunk_chars, "12000", SIZE, 1000, 1L << 26),
    FIELD(max_output, "4194304", SIZE, 4096, 1L << 30),
    FIELD(max_body, "8388608", SIZE, 1024, 1L << 30),
    STRING(listen_addr, "127.0.0.1"),
    NUMBER(port, 8787, 1, 65535),
    NUMBER(max_conns, 64, 1, 4096),
    FIELD(token, "", SECRET, 0, 0)};
#define COUNT (sizeof fields / sizeof fields[0])

static int assign(config *c, const setting *s, const char *v)
{
    void *target = (char *)c + s->offset;
    char *end;
    errno = 0;
    if (s->type == REAL) {
        double d = strtod(v, &end);
        if (errno || end == v || *end || !isfinite(d) || d > s->max)
            return -1;
        *(double *)target = d;
    } else if (s->type == INTEGER || s->type == SIZE) {
        long n = strtol(v, &end, 10);
        if (errno || end == v || *end || n < s->min || n > s->max)
            return -1;
        if (s->type == INTEGER)
            *(int *)target = (int)n;
        else
            *(size_t *)target = (size_t)n;
    } else {
        if (strpbrk(v, "\r\n") || strlen(v) >= s->capacity)
            return -1;
        if (!strcmp(s->key, "local_api")) {
            if (str_ieq(v, "openai"))
                v = "openai";
            else if (str_ieq(v, "ollama"))
                v = "ollama";
            else if (str_ieq(v, "managed"))
                v = "managed";
            else
                return -1;
        } else if (!strcmp(s->key, "default_cloud") || !strcmp(s->key, "mcp_cloud")) {
            cloud_id id;
            if (cloud_parse(v, &id))
                return -1;
            v = cloud_name(id);
        } else if (!strcmp(s->key, "default_strategy")) {
            strategy id;
            if (strategy_parse(v, &id))
                return -1;
        } else if (!strcmp(s->key, "local_url") && (strncmp(v, "http://", 7) || !v[7]))
            return -1;
        strcpy(target, v);
        if (!strcmp(s->key, "local_url")) {
            size_t n = strlen(v);
            while (n > 7 && ((char *)target)[n - 1] == '/')
                ((char *)target)[--n] = 0;
        }
    }
    return 0;
}

void config_defaults(config *c)
{
    memset(c, 0, sizeof *c);
    for (size_t i = 0; i < COUNT; ++i)
        assign(c, &fields[i], fields[i].initial);
}

int config_set(config *c, const char *key, const char *v)
{
    for (size_t i = 0; i < COUNT; ++i)
        if (!strcmp(fields[i].key, key))
            return assign(c, &fields[i], v);
    return -1;
}

static int read_settings(config *c, FILE *f, const char *path, char *err, size_t cap)
{
    size_t size = 0, number = 0;
    char *line = NULL;
    int rc = 0;
    while (getline(&line, &size, f) >= 0) {
        ++number;
        str_trim(line);
        if (!*line || *line == '#' || *line == ';')
            continue;
        char *value = strchr(line, '=');
        if (value) {
            *value++ = 0;
            str_trim(line);
            str_trim(value);
            size_t n = strlen(value);
            if (n >= 2 && (*value == '"' || *value == '\'') && value[n - 1] == *value) {
                value[n - 1] = 0;
                ++value;
            }
            /* Existing installs keep their config. Discard retired commands and use the
             * new default when the saved provider was retired. */
            if (!strcmp(line, "claude_cmd") || !strcmp(line, "gemini_cmd"))
                continue;
            if ((!strcmp(line, "default_cloud") || !strcmp(line, "mcp_cloud")) &&
                (str_ieq(value, "claude") || str_ieq(value, "gemini"))) {
                value = !strcmp(line, "mcp_cloud") ? "host" : "codex";
            }
            if (!config_set(c, line, value))
                continue;
        }
        snprintf(err, cap, "%s:%zu: invalid configuration entry", path, number);
        rc = -1;
        break;
    }
    if (ferror(f)) {
        snprintf(err, cap, "reading %s: %s", path, strerror(errno));
        rc = -1;
    }
    free(line);
    return rc;
}

/*
 * When the caller supplies a path, a missing file is an error. Otherwise the loader
 * consults HYBRID_LLMS_CONFIG and then the default locations. Environment overrides are
 * applied after the file is read.
 */
int config_load(config *c, const char *path, char *err, size_t cap)
{
    if (!path)
        path = getenv("HYBRID_LLMS_CONFIG");
    int required = path && *path;
    sbuf location = {0};
    if (!required) {
        const char *xdg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
        if (xdg && *xdg)
            sb_printf(&location, "%s/hybrid-llms/config", xdg);
        if (!location.len || access(location.s, F_OK)) {
            sb_reset(&location);
            if (home && *home)
                sb_printf(&location, "%s/.config/hybrid-llms/config", home);
        }
        path = location.s;
    }
    int rc = 0;
    if (path && *path) {
        FILE *f = fopen(path, "r");
        if (f) {
            rc = read_settings(c, f, path, err, cap);
            fclose(f);
            snprintf(c->loaded_from, sizeof c->loaded_from, "%s", path);
        } else if (required || errno != ENOENT) {
            snprintf(err, cap, "%s: %s", path, strerror(errno));
            rc = -1;
        }
    }
    sb_free(&location);
    for (size_t i = 0; !rc && i < COUNT; ++i) {
        char env[96];
        const char *key = fields[i].key;
        const char *suffix = !strcmp(key, "default_strategy") ? "strategy"
                             : !strcmp(key, "listen_addr")    ? "listen"
                                                              : key;
        snprintf(env, sizeof env, "HYBRID_LLMS_%s", suffix);
        for (char *p = env; *p; ++p)
            *p = (char)toupper((unsigned char)*p);
        const char *v = getenv(env);
        if (v && *v && assign(c, &fields[i], v)) {
            snprintf(err, cap, "invalid value for %s", env);
            rc = -1;
        }
    }
    return rc;
}

void config_for_request(config *request, const config *server)
{
    *request = *server;
    config current;
    config_defaults(&current);
    const char *path = *server->loaded_from ? server->loaded_from : NULL;
    char err[512];
    /* A missing or broken file must never leave an opt-in feature enabled. */
    if (config_load(&current, path, err, sizeof err)) {
        request->features = (feature_flags){0};
        return;
    }
    request->features = current.features;
    if (strcmp(current.local_api, server->local_api))
        return;
    /* Keep startup settings (including the listener and credentials) and pin the
     * model for the full request, even when a strategy runs several local steps. */
    strcpy(request->local_model, current.local_model);
}

void config_print(const config *c)
{
    printf("# configuration: %s\n", *c->loaded_from ? c->loaded_from : "defaults and environment");
    for (size_t i = 0; i < COUNT; ++i) {
        const setting *s = &fields[i];
        const void *value = (const char *)c + s->offset;
        printf("%s = ", s->key);
        switch (s->type) {
        case REAL:
            printf("%g\n", *(const double *)value);
            break;
        case INTEGER:
            printf("%d\n", *(const int *)value);
            break;
        case SIZE:
            printf("%zu\n", *(const size_t *)value);
            break;
        case SECRET:
            puts(*(const char *)value ? "(set)" : "");
            break;
        case TEXT:
            puts(value);
            break;
        }
    }
}
