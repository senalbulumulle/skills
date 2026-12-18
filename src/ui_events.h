#ifndef HYBRID_UI_EVENTS_H
#define HYBRID_UI_EVENTS_H

/* The dashboard listens only while its local web server is running. */
typedef struct {
    int fd;
    char id[64];
    const char *strategy;
    long long started_ms;
} ui_run;

ui_run ui_run_start(const char *strategy);
void ui_step(const ui_run *run, const char *phase, const char *backend, const char *step, long long ms);
void ui_run_end(ui_run *run, const char *phase);
/* Direct model calls bypass the hybrid strategy runner but still have one measured step. */
ui_run ui_direct_start(const char *backend);
void ui_direct_end(ui_run *run, int result);
void ui_http_fault(int status, const char *type);

#endif
