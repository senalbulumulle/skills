#define _POSIX_C_SOURCE 200809L
#include "engine.h"
#include "hybrid.h"
#include "local.h"
#include "mcp.h"
#include "research.h"
#include "server.h"
#include "ui_events.h"

#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int usage(FILE *f)
{
    fputs("Usage\n"
          "  hybrid-llms [--config FILE] [-v|-q] COMMAND\n"
          "\n"
          "Commands\n"
          "  ask [OPTIONS] [PROMPT...]             Run a prompt with the selected strategy\n"
          "  local [OPTIONS] [PROMPT...]           Run a prompt with a local model\n"
          "  cloud codex [PROMPT...]               Send a prompt directly to Codex\n"
          "\n"
          "  research search QUERY [PROVIDER]      Search the web and return sources as JSON\n"
          "  research cve CVE-ID                   Retrieve a CVE Program record\n"
          "  research local QUESTION               Research with the configured local model\n"
          "  mcp                                   Serve Codex over stdio\n"
          "  serve [--listen ADDR] [--port N]      Serve the HTTP API\n"
          "  engine start [MODEL]                  Start the managed engine\n"
          "  engine stop                           Stop the managed engine\n"
          "  engine status                         Show managed engine status\n"
          "\n"
          "  models                                List local models\n"
          "  status                                Show local and cloud backend status\n"
          "  settings                              Show dashboard settings as JSON\n"
          "  config                                Show the effective configuration\n"
          "  version                               Print the version\n"
          "  help                                  Show this help\n"
          "\n"
          "Options for ask and local\n"
          "  -m, --model MODEL          Select the local model\n"
          "  --system TEXT              Set the system prompt\n"
          "\n"
          "Additional options for ask\n"
          "  -s, --strategy STRATEGY    Select a strategy (see below)\n"
          "  -c, --cloud codex|none     Select the cloud backend or disable it\n"
          "  -f, --context-file FILE    Read context from FILE or use - for stdin\n"
          "  --threshold 0..100         Set the cascade confidence threshold\n"
          "  --json                     Print the result as JSON\n"
          "\n"
          "Strategies\n"
          "  auto, local, cloud, cascade, draft-review, plan-execute, compress\n"
          "\n"
          "Input\n"
          "  Omit PROMPT or use - to read it from stdin.\n"
          "  When reading context from stdin, pass the prompt as an argument.\n",
          f);
    return f == stderr ? 2 : 0;
}

static int report(const char *message)
{
    fprintf(stderr, "hybrid-llms: %s\n", message);
    return 1;
}

static void display(json *obj)
{
    char *text = json_dump(obj);
    puts(text);
    free(text);
    json_free(obj);
}

static int read_text(const char *path, sbuf *text)
{
    FILE *f = !strcmp(path, "-") ? stdin : fopen(path, "rb");
    if (!f) {
        perror(path);
        return -1;
    }
    char bytes[8192];
    size_t n;
    while ((n = fread(bytes, 1, sizeof bytes, f)))
        sb_append(text, bytes, n);
    int failed = ferror(f);
    if (failed)
        perror(path);
    if (f != stdin)
        fclose(f);
    return failed ? -1 : 0;
}

static int generate(const config *c, const char *command, int argc, char **args)
{
    hybrid_req q = {.threshold = -1};
    strategy_parse(c->default_strategy, &q.strat);
    cloud_parse(c->default_cloud, &q.cloud);
    int direct = !strcmp(command, "cloud"), local = !strcmp(command, "local");
    int i = 0, as_json = 0;
    const char *file = NULL;
    if (direct) {
        if (!argc || !str_ieq(args[i++], "codex"))
            return usage(stderr);
        q.cloud = CLOUD_CODEX;
        q.strat = S_CLOUD;
    } else {
        if (local)
            q.strat = S_LOCAL;
        while (i < argc && *args[i] == '-' && args[i][1]) {
            const char *key = args[i++];
            if (!strcmp(key, "--"))
                break;
            if (!local && !strcmp(key, "--json")) {
                as_json = 1;
                continue;
            }
            if (i == argc)
                return usage(stderr);
            const char *value = args[i++];
            if (!strcmp(key, "--system"))
                q.system = value;
            else if (!strcmp(key, "-m") || !strcmp(key, "--model"))
                q.local_model = value;
            else if (local)
                return usage(stderr);
            else if (!strcmp(key, "-f") || !strcmp(key, "--context-file"))
                file = value;
            else if (!strcmp(key, "-s") || !strcmp(key, "--strategy")) {
                if (strategy_parse(value, &q.strat))
                    return usage(stderr);
            } else if (!strcmp(key, "-c") || !strcmp(key, "--cloud")) {
                if (cloud_parse(value, &q.cloud) || q.cloud == CLOUD_HOST)
                    return usage(stderr);
            } else if (!strcmp(key, "--threshold")) {
                char *end;
                long n = strtol(value, &end, 10);
                if (end == value || *end || n < 0 || n > 100)
                    return usage(stderr);
                q.threshold = (int)n;
            } else
                return usage(stderr);
        }
    }
    /*
     * The prompt and the optional context each have their own buffer. If the context
     * consumes stdin, the command line must supply the prompt because the same stream
     * cannot be read twice.
     */
    sbuf prompt = {0}, context = {0};
    int rc = 1;
    if (file && read_text(file, &context))
        goto done;
    if (i == argc || (i == argc - 1 && !strcmp(args[i], "-"))) {
        if (file && !strcmp(file, "-")) {
            rc = report("provide a prompt when context uses stdin");
            goto done;
        }
        if (read_text("-", &prompt))
            goto done;
    } else
        for (; i < argc; ++i)
            sb_printf(&prompt, "%s%s", prompt.len ? " " : "", args[i]);
    q.prompt = prompt.s ? str_trim(prompt.s) : "";
    q.context = context.s;
    if (!*q.prompt) {
        rc = 2;
        report("empty prompt");
        goto done;
    }
    char err[1024];
    if (direct) {
        sbuf answer = {0};
        ui_run ui = ui_direct_start("cloud");
        int result = cloud_ask(c, CLOUD_CODEX, q.prompt, &answer, err, sizeof err);
        ui_direct_end(&ui, result);
        if (result)
            rc = report(err);
        else {
            puts(answer.s);
            rc = 0;
        }
        sb_free(&answer);
        goto done;
    }
    /*
     * Plain output sends the answer to stdout and the run summary to stderr so pipelines
     * receive the answer alone. JSON output includes the run details in the result object.
     */
    hybrid_res result;
    if (hybrid_run(c, &q, &result, err, sizeof err))
        rc = report(err);
    else {
        rc = 0;
        if (as_json)
            display(hybrid_res_json(&result, &q));
        else {
            puts(result.answer);
            if (!direct) {
                char *line = hybrid_res_summary(&result, &q);
                fprintf(stderr, "%s\n", line);
                free(line);
            }
        }
    }
    hybrid_res_free(&result);
done:
    sb_free(&prompt);
    sb_free(&context);
    return rc;
}

static int engine(const config *c, int argc, char **args)
{
    char err[1024];
    if (strcmp(c->local_api, "managed"))
        return report("engine requires the managed backend");
    if (argc == 1 && !strcmp(*args, "status")) {
        display(engine_status_json(c));
        return 0;
    }
    if (argc == 1 && !strcmp(*args, "stop")) {
        if (engine_stop(c, err, sizeof err))
            return report(err);
        puts("engine stopped");
        return 0;
    }
    if (!argc || argc > 2 || strcmp(*args, "start"))
        return usage(stderr);
    model_info m;
    if (models_resolve(c, argc == 2 ? args[1] : c->local_model, &m, err, sizeof err))
        return report(err);
    char url[128], model[4200];
    int rc = engine_ensure(c, &m, url, sizeof url, model, sizeof model, err, sizeof err);
    if (!rc)
        printf("engine ready: %s (%s) at %s\n", m.name, model_kind_name(m.kind), url);
    model_info_free(&m);
    return rc ? report(err) : 0;
}

static int research(const config *cfg, int argc, char **argv)
{
    if (argc < 2 || argc > 3)
        return usage(stderr);
    const char *tool, *field;
    if (!strcmp(argv[0], "search")) {
        tool = "web_search";
        field = "query";
    } else if (argc == 2 && !strcmp(argv[0], "cve")) {
        tool = "cve_lookup";
        field = "id";
    } else if (argc == 2 && !strcmp(argv[0], "local")) {
        tool = "local_research";
        field = "question";
    } else
        return usage(stderr);
    json *params = json_new_obj(), *args = json_new_obj();
    json_set_str(params, "name", tool);
    json_set_str(args, field, argv[1]);
    if (argc == 3)
        json_set_str(args, "provider", argv[2]);
    json_set(params, "arguments", args);
    int status;
    char *text = research_execute(cfg, params, &status);
    if (status)
        report(text);
    else
        puts(text);
    hybrid_research_free(text);
    json_free(params);
    return status == 0 ? 0 : (status == -32602 ? 2 : 1);
}

static int command(config *c, const char *name, int argc, char **args)
{
    if (!strcmp(name, "ask") || !strcmp(name, "local") || !strcmp(name, "cloud"))
        return generate(c, name, argc, args);
    if (!strcmp(name, "research"))
        return research(c, argc, args);
    if (!strcmp(name, "engine"))
        return engine(c, argc, args);
    if (!strcmp(name, "serve")) {
        for (int i = 0; i < argc; i += 2) {
            const char *key = !strcmp(args[i], "--port")     ? "port"
                              : !strcmp(args[i], "--listen") ? "listen_addr"
                                                             : NULL;
            if (!key || i + 1 == argc || config_set(c, key, args[i + 1]))
                return usage(stderr);
        }
        return server_main(c);
    }
    if (argc)
        return usage(stderr);
    if (!strcmp(name, "mcp"))
        return mcp_main(c);
    if (!strcmp(name, "config")) {
        config_print(c);
        return 0;
    }
    if (!strcmp(name, "settings")) {
        /* Settings must be readable even if the configured model server is down. */
        json *state = json_new_obj(), *flags = json_new_obj();
        json_set_str(state, "config_file", c->loaded_from);
        json_set_bool(flags, "suggest_advanced_prompts", c->features.suggest_advanced_prompts);
        json_set_bool(flags, "team_work_mode", c->features.team_work_mode);
        json_set_bool(flags, "team_work_progress", c->features.team_work_progress);
        json_set_num(flags, "team_work_max_rounds", c->features.team_work_max_rounds);
        json_set_str(flags, "team_work_local_model", c->features.team_work_local_model);
        json_set(state, "features", flags);
        /* Only expose fields shown by the dashboard. Never dump credentials or command lines. */
        json *runtime = json_new_obj();
        json_set_str(runtime, "local_api", c->local_api);
        json_set_str(runtime, "local_model", c->local_model);
        json_set_num(runtime, "local_timeout", c->local_timeout);
        json_set_str(runtime, "default_cloud", c->default_cloud);
        json_set_str(runtime, "mcp_cloud", c->mcp_cloud);
        json_set_num(runtime, "cloud_timeout", c->cloud_timeout);
        json_set_str(runtime, "default_strategy", c->default_strategy);
        json_set_num(runtime, "cascade_threshold", c->cascade_threshold);
        json_set_num(runtime, "compress_threshold", c->compress_threshold);
        json_set_str(runtime, "listen_addr", c->listen_addr);
        json_set_num(runtime, "port", c->port);
        json_set_num(runtime, "max_conns", c->max_conns);
        json_set_num(runtime, "max_depth", c->max_depth);
        json_set_num(runtime, "max_output", c->max_output);
        json_set_num(runtime, "chunk_chars", c->chunk_chars);
        json_set(state, "runtime", runtime);
        display(state);
        return 0;
    }
    if (!strcmp(name, "status")) {
        json *status = json_new_obj();
        json_set_str(status, "config_file", c->loaded_from);
        json_set_str(status, "version", HYBRID_VERSION);
        json_set_str(status, "default_cloud", c->default_cloud);
        json_set_str(status, "mcp_cloud", c->mcp_cloud);
        json_set_str(status, "default_strategy", c->default_strategy);
        json_set(status, "local", local_status_json(c));
        json_set(status, "cloud", cloud_status_json(c));
        display(status);
        return 0;
    }
    if (!strcmp(name, "models")) {
        char err[512];
        json *models = local_models_json(c, err, sizeof err);
        if (!models)
            return report(err);
        if (!models->len)
            puts("(no models found)");
        for (size_t i = 0; i < models->len; ++i) {
            json *item = models->items[i];
            const char *kind = json_get_str(item, "kind");
            if (kind)
                printf("%-6s %8.2f GB  ", kind, json_get_num(item, "size_gb", 0));
            puts(json_get_str(item, "name"));
        }
        json_free(models);
        return 0;
    }
    return usage(stderr);
}

int main(int argc, char **argv)
{
    int i = 1, level = -1;
    const char *path = NULL;
    while (i < argc) {
        const char *v = argv[i];
        if (!strcmp(v, "--config") && i + 1 < argc)
            path = argv[++i];
        else if (!strcmp(v, "-q") || !strcmp(v, "--quiet"))
            level = LOG_ERROR;
        else if (!strcmp(v, "-v") || !strcmp(v, "--verbose"))
            level = LOG_DEBUG;
        else
            break;
        ++i;
    }
    if (i == argc)
        return usage(stderr);
    const char *name = argv[i++];
    if (!strcmp(name, "help") || !strcmp(name, "--help") || !strcmp(name, "-h"))
        return usage(stdout);
    if (!strcmp(name, "version") || !strcmp(name, "--version")) {
        puts("hybrid-llms " HYBRID_VERSION);
        return 0;
    }
    signal(SIGPIPE, SIG_IGN);
    g_log_level = level >= 0 ? level : LOG_WARN;
    char err[1024];
    config c;
    config_defaults(&c);
    if (config_load(&c, path, err, sizeof err))
        return report(err);
    int rc = command(&c, name, argc - i, argv + i);
    engine_shutdown_owned(&c);
    return rc;
}
