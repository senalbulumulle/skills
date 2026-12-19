#define _POSIX_C_SOURCE 200809L
#include "ui_events.h"
#include "json.h"
#include "util.h"

#include <fcntl.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

static int connect_dashboard(void)
{
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    const char *home = getenv("HOME");
    if (!home || snprintf(addr.sun_path, sizeof addr.sun_path, "%s/.cache/hybrid-llms/ui.sock", home)
                     >= (int)sizeof addr.sun_path)
        return -1;
    int fd = socket(AF_UNIX, SOCK_DGRAM, 0);
    if (fd < 0)
        return -1;
    if (fcntl(fd, F_SETFD, FD_CLOEXEC) || fcntl(fd, F_SETFL, O_NONBLOCK) ||
        connect(fd, (struct sockaddr *)&addr, sizeof addr)) {
        close(fd);
        return -1;
    }
    return fd;
}

static void publish(int fd, json *event)
{
    char *data = json_dump(event);
    (void)send(fd, data, strlen(data), 0);
    free(data);
    json_free(event);
}

void ui_step(const ui_run *run, const char *phase, const char *backend, const char *step, long long ms)
{
    if (run->fd < 0)
        return;
    json *event = json_new_obj();
    json_set_str(event, "id", run->id);
    json_set_str(event, "strategy", run->strategy);
    json_set_str(event, "phase", phase);
    if (backend) {
        json_set_str(event, "backend", backend);
        json_set_str(event, "step", step);
        json_set_num(event, "ms", (double)ms);
    }
    publish(run->fd, event);
}

ui_run ui_run_start(const char *strategy)
{
    static atomic_ulong sequence;
    ui_run run = {.fd = connect_dashboard(), .strategy = strategy, .started_ms = now_ms()};
    if (run.fd >= 0) {
        snprintf(run.id, sizeof run.id, "%ld-%lld-%lu", (long)getpid(), run.started_ms, atomic_fetch_add(&sequence, 1));
        ui_step(&run, "start", NULL, NULL, 0);
    }
    return run;
}

void ui_team(const ui_run *run, const char *stage, const char *model, int round, int limit,
             const long long *times, int tokens)
{
    if (run->fd < 0)
        return;
    json *event = json_new_obj(), *durations = json_new_arr();
    json_set_str(event, "id", run->id);
    json_set_str(event, "phase", "team");
    json_set_str(event, "stage", stage);
    json_set_str(event, "model", model);
    json_set_num(event, "round", round);
    json_set_num(event, "limit", limit);
    json_set_num(event, "elapsed", now_ms() - run->started_ms);
    if (tokens)
        json_set_num(event, "tokens", tokens);
    for (int i = 0; i < round; ++i)
        json_push(durations, json_new_num(times[i]));
    json_set(event, "times", durations);
    publish(run->fd, event);
}

void ui_run_end(ui_run *run, const char *phase)
{
    if (run->fd >= 0) {
        ui_step(run, phase, NULL, NULL, 0);
        close(run->fd);
    }
}

void ui_http_fault(int status, const char *type)
{
    int fd = connect_dashboard();
    if (fd >= 0) {
        json *event = json_new_obj();
        json_set_str(event, "phase", "fault");
        json_set_str(event, "type", type);
        json_set_num(event, "status", status);
        publish(fd, event);
        close(fd);
    }
}

ui_run ui_direct_start(const char *backend)
{
    ui_run run = ui_run_start(backend);
    ui_step(&run, "step-start", backend, "answer", 0);
    return run;
}

void ui_direct_end(ui_run *run, int result)
{
    ui_step(run, result ? "step-failed" : "step-done", run->strategy, "answer", now_ms() - run->started_ms);
    ui_run_end(run, result ? "failed" : "complete");
}
