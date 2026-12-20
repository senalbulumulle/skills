#include "team.h"
#include "cloud.h"
#include "http.h"
#include "local.h"
#include "ui_events.h"

#include <fcntl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* One process per MCP connection. A rotating capability prevents stale or
 * concurrent reviews from spending the next round twice. */
typedef struct {
    char key[33], model[512];
    char *task, *proposal;
    int busy, round, limit, tokens;
    long long began, updated, times[8];
    ui_run ui;
} team;

static team sessions[32];
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static void progress(team *t, const char *stage)
{
    if (t->round)
        t->times[t->round - 1] = now_ms() - t->began;
    ui_team(&t->ui, stage, t->model, t->round, t->limit, t->times, t->tokens);
}

static void finish(team *t, const char *stage)
{
    progress(t, stage);
    if (t->ui.fd >= 0)
        close(t->ui.fd);
    free(t->task);
    free(t->proposal);
    *t = (team){0};
}

void team_shutdown(void)
{
    for (size_t i = 0; i < 32; i++)
        if (sessions[i].task)
            finish(&sessions[i], "cancelled");
}

static json *failure(char *err, size_t cap, const char *reason)
{
    snprintf(err, cap, "%s", reason);
    return NULL;
}

static int blank(const char *s)
{
    return !s || !s[strspn(s, " \n\t\r")];
}

static json *result(team *t, const char *status)
{
    json *out = json_new_obj();
    json_set_str(out, "status", status);
    json_set_num(out, "round", t->round);
    json_set_num(out, "remaining", t->limit - t->round);
    if (!strcmp(status, "review")) {
        json_set_str(out, "session", t->key);
        json_set_str(out, "role", "local");
        json_set_str(out, "proposal", t->proposal);
    }
    return out;
}

json *team_exchange(const config *c, const json *args, char *err, size_t cap)
{
    const char *action = json_get_str(args, "action"), *key = json_get_str(args, "session");
    const char *objective = json_get_str(args, "objective"), *context = json_get_str(args, "context");
    const char *feedback = json_get_str(args, "feedback"), *issues = json_get_str(args, "issues");
    int start = !strcmp(action, "start"), review = !strcmp(action, "review");
    if (cloud_depth())
        return failure(err, cap, "Nested Team Work Mode is unavailable.");
    if (!c->features.team_work_mode)
        return failure(err, cap, "Enable Team Work Mode in Settings → Features and save changes.");
    if (start ? (key || blank(objective) || feedback || issues)
              : (blank(key) || objective || context || (review ? blank(feedback) : (feedback || issues))))
        return failure(err, cap, "Start with an objective. Review with the latest session and feedback.");
    char *input = json_dump(args);
    if (strlen(input) > 8192) {
        free(input);
        return failure(err, cap, "Keep each exchange under 8192 bytes.");
    }

    pthread_mutex_lock(&lock);
    team *t = NULL;
    for (size_t i = 0; i < 32; i++) {
        team *slot = &sessions[i];
        if (slot->busy)
            continue;
        if (slot->task && now_ms() - slot->updated >= 600000)
            finish(slot, "expired");
        if (start ? !slot->task : slot->task && !strcmp(slot->key, key))
            t = slot;
    }
    if (!t) {
        pthread_mutex_unlock(&lock);
        free(input);
        return failure(err, cap, "Session unavailable, expired, busy or at capacity.");
    }
    if (start) {
        t->task = input;
        t->limit = c->features.team_work_max_rounds;
        const char *model = c->features.team_work_local_model;
        snprintf(t->model, sizeof t->model, "%s", *model ? model : c->local_model);
        t->ui = c->features.team_work_progress ? ui_run_start("Team Work Mode") : (ui_run){.fd = -1};
    } else {
        free(input);
        if (!review) {
            const char *status = !strcmp(action, "finish") ? "complete" : "cancelled";
            json *out = result(t, status);
            finish(t, status);
            pthread_mutex_unlock(&lock);
            return out;
        }
        if (t->round >= t->limit) {
            pthread_mutex_unlock(&lock);
            return failure(err, cap, "Round limit reached. Finish the session.");
        }
        progress(t, "review");
    }
    t->busy = 1;
    pthread_mutex_unlock(&lock);

    t->round++;
    t->began = now_ms();
    progress(t, start ? "analysis" : t->round == 2 ? "peer review" : "refinement");
    sbuf prompt = {0}, answer = {0};
    sb_puts(&prompt, t->task);
    if (review)
        sb_printf(&prompt, "\nPrevious proposal:\n%s\nCodex feedback:\n%s\nOutstanding issues:\n%s",
                  t->proposal, feedback, issues ? issues : "");
    local_team_tokens = 0;
    char used[512] = "";
    int rc = local_simple(c, "You are an independent technical reviewer. Propose a solution, then revise "
                          "it when given feedback. Return a concise proposal, supporting evidence, tests "
                          "and unresolved disagreements. Never execute tasks or provide private reasoning.",
                          prompt.s, t->model, &answer, used, sizeof used, err, cap);
    t->tokens += local_team_tokens;
    local_team_tokens = -1;
    sb_free(&prompt);
    if (*used)
        snprintf(t->model, sizeof t->model, "%s", used);
    pthread_mutex_lock(&lock);
    json *out = NULL;
    int cancelled = http_cancel && atomic_load(http_cancel);
    if (cancelled || rc || answer.len > 8192) {
        finish(t, cancelled ? "cancelled" : "failed");
        if (cancelled || !rc)
            failure(err, cap, cancelled ? "Collaboration cancelled." : "Local proposal too long.");
    } else {
        free(t->proposal);
        t->proposal = sb_take(&answer);
        unsigned char random[16];
        arc4random_buf(random, sizeof random);
        for (int i = 0; i < 16; ++i)
            snprintf(t->key + i * 2, 3, "%02x", random[i]);
        t->updated = now_ms();
        t->busy = 0;
        progress(t, "review");
        out = result(t, "review");
    }
    pthread_mutex_unlock(&lock);
    sb_free(&answer);
    return out;
}

/* The dashboard owns approvals, accounting and the single cloud run. Connect
 * through its private socket so custom dashboard ports work without discovery. */
json *cloud_team_exchange(const config *c, const json *args, char *err, size_t cap)
{
    if (cloud_depth() || !c->max_depth)
        return failure(err, cap, "Nested cloud collaboration is disabled.");
    int start = !strcmp(json_get_str(args, "action"), "start");
    const char *workspace = json_get_str(args, "workspace");
    size_t expected = start && workspace ? 3 : 2;
    if (args->len != expected || blank(json_get_str(args, start ? "prompt" : "id")))
        return failure(err, cap, "Start with a prompt, or wait or cancel with the run id.");
    if (workspace && workspace[0] != '/')
        return failure(err, cap, "Use the absolute project directory as workspace.");

    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    const char *home = getenv("HOME");
    if (!home || snprintf(addr.sun_path, sizeof addr.sun_path, "%s/.cache/hybrid-llms/team.sock", home)
                     >= (int)sizeof addr.sun_path)
        return failure(err, cap, "Cloud dashboard socket path unavailable.");
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    struct timeval timeout = {.tv_sec = 25};
    if (fd < 0 || fcntl(fd, F_SETFD, FD_CLOEXEC) ||
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout) ||
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout) ||
        connect(fd, (struct sockaddr *)&addr, sizeof addr)) {
        if (fd >= 0)
            close(fd);
        return failure(err, cap, "Start the updated hybrid-ui dashboard before using $team_work_mode_cloud.");
    }
    sbuf request = {0}, response = {0};
    json_dump_into(&request, args);
    sb_putc(&request, '\n');
    if (request.len <= 65536 && !write_all(fd, request.s, request.len)) {
        char block[4096];
        ssize_t n;
        while (response.len < 4 * 1024 * 1024 && (n = read(fd, block, sizeof block)) > 0) {
            sb_append(&response, block, (size_t)n);
            if (block[n - 1] == '\n')
                break;
        }
    }
    close(fd);
    sb_free(&request);
    json *out = response.len ? json_parse(response.s, response.len, NULL, 0) : NULL;
    sb_free(&response);
    if (!json_get_str(out, "state")) {
        const char *error = json_get_str(out, "error");
        failure(err, cap, error ? error : "Cloud dashboard did not respond. Check the current run before retrying.");
        json_free(out);
        return NULL;
    }
    return out;
}
