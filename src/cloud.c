#define _POSIX_C_SOURCE 200809L
#include "cloud.h"
#include "proc.h"

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static const char *const names[] = {"none", "host", "codex"};

const char *cloud_name(cloud_id id)
{
    return (unsigned)id < sizeof names / sizeof names[0] ? names[id] : "none";
}

int cloud_parse(const char *name, cloud_id *id)
{
    for (size_t i = 0; name && i < sizeof names / sizeof names[0]; ++i) {
        if (str_ieq(name, names[i])) {
            *id = (cloud_id)i;
            return 0;
        }
    }
    return -1;
}

/*
 * Each nested CLI inherits a depth counter. Invalid text maps to the largest depth so a
 * malformed environment value cannot reset the recursion guard.
 */
int cloud_depth(void)
{
    const char *value = getenv("HYBRID_LLMS_DEPTH");
    if (!value || !*value)
        return 0;
    char *end;
    long depth = strtol(value, &end, 10);
    return *end || depth < 0 || depth > INT_MAX ? INT_MAX : (int)depth;
}

static int read_answer(const char *path, size_t limit, sbuf *answer, char *err, size_t cap)
{
    FILE *file = fopen(path, "rb");
    if (!file) {
        snprintf(err, cap, "cannot open Codex reply: %s", strerror(errno));
        return -1;
    }
    char block[4096];
    size_t count;
    int rc = 0;
    while ((count = fread(block, 1, sizeof block, file))) {
        if (count > limit - answer->len) {
            snprintf(err, cap, "Codex reply exceeds max_output");
            rc = -1;
            break;
        }
        sb_append(answer, block, count);
    }
    if (ferror(file)) {
        snprintf(err, cap, "cannot read Codex reply: %s", strerror(errno));
        rc = -1;
    }
    fclose(file);
    return rc;
}

int cloud_ask(const config *c, cloud_id id, const char *prompt, sbuf *out, char *err, size_t cap)
{
    int depth = cloud_depth();
    if (id != CLOUD_CODEX || depth >= c->max_depth) {
        snprintf(err, cap, "Codex subprocess unavailable for cloud=%s at depth %d", cloud_name(id), depth);
        return -1;
    }
    argvec args;
    if (argv_split(c->codex_cmd, &args, err, cap))
        return -1;
    int rc = -1, status = -1, timeout = 0;
    sbuf path = {0}, reply = {0}, diagnostic = {0};
    if (!prog_on_path(args.argv[0])) {
        snprintf(err, cap, "%s not found on PATH", args.argv[0]);
        goto done;
    }
    if (argv_has(&args, "{out}")) {
        const char *dir = getenv("TMPDIR");
        sb_printf(&path, "%s/hybrid-codex-XXXXXX", dir && *dir ? dir : "/tmp");
        int fd = mkstemp(path.s);
        if (fd < 0) {
            snprintf(err, cap, "cannot create Codex output file: %s", strerror(errno));
            sb_free(&path);
            goto done;
        }
        close(fd);
        argv_subst(&args, "out", path.s);
    }
    int inline_prompt = argv_has(&args, "{prompt}");
    if (inline_prompt)
        argv_subst(&args, "prompt", prompt);
    char level[64];
    snprintf(level, sizeof level, "HYBRID_LLMS_DEPTH=%d", depth + 1);
    const char *env[] = {level, "NO_COLOR=1", NULL};
    if (proc_run(args.argv, env, inline_prompt ? "" : prompt, inline_prompt ? 0 : strlen(prompt),
                 c->cloud_timeout, c->max_output, &reply, &diagnostic, &status, &timeout, err, cap))
        goto done;
    if (timeout || status) {
        if (timeout)
            snprintf(err, cap, "Codex timed out after %d seconds", c->cloud_timeout);
        else
            snprintf(err, cap, "Codex exited with status %d: %.400s", status,
                     diagnostic.s ? diagnostic.s : "");
        goto done;
    }
    /*
     * A command using {out} writes its final answer to the temporary file. Discard
     * captured stdout before reading that file because the CLI can also print progress to
     * stdout.
     */
    if (path.len) {
        sb_reset(&reply);
        if (read_answer(path.s, c->max_output, &reply, err, cap))
            goto done;
    }
    if (reply.len)
        str_strip_ansi(reply.s);
    if (!reply.len || !*str_trim(reply.s)) {
        snprintf(err, cap, "Codex produced an empty reply");
        goto done;
    }
    sb_puts(out, reply.s);
    rc = 0;
done:
    if (path.len)
        unlink(path.s);
    sb_free(&path);
    sb_free(&reply);
    sb_free(&diagnostic);
    argv_free(&args);
    return rc;
}

json *cloud_status_json(const config *c)
{
    json *status = json_new_obj(), *cli = json_new_obj();
    argvec args;
    char err[128];
    int parsed = !argv_split(c->codex_cmd, &args, err, sizeof err);
    json_set_str(cli, "command", c->codex_cmd);
    json_set_bool(cli, "installed", parsed && prog_on_path(args.argv[0]));
    if (parsed)
        argv_free(&args);
    json_set(status, "codex", cli);
    json_set_num(status, "depth", cloud_depth());
    json_set_num(status, "max_depth", c->max_depth);
    return status;
}
