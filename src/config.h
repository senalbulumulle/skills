/*
 * config.h - runtime configuration (file + environment).
 */
#ifndef HYBRID_CONFIG_H
#define HYBRID_CONFIG_H

#include <stddef.h>

typedef struct {
    int suggest_advanced_prompts;
    int team_work_mode;
    int team_work_max_rounds;
    int team_work_progress;
    char team_work_local_model[512];
} feature_flags;

typedef struct {
    feature_flags features;
    /*
     * Managed mode resolves local_model against models_dir and launches llama_cmd or
     * mlx_cmd. Ollama and OpenAI-compatible backends use local_url and pass the model
     * identifier to that server.
     */
    char local_api[16];
    char local_url[512];
    char local_model[512];
    char models_dir[1024];
    char llama_cmd[1024];
    char mlx_cmd[1024];
    /*
     * The managed engine listens on engine_port and receives engine_ctx through {ctx}.
     * The load timeout is in seconds. A nonzero keep-alive setting leaves the process
     * available after the caller exits.
     */
    int engine_port;
    int engine_ctx;
    int engine_load_timeout;
    int engine_keep_alive;
    /*
     * External backends can use the API key. The request timeout is in seconds. Negative
     * temperature leaves sampling to the backend, and Ollama uses its own context size
     * when local_num_ctx is zero. strip_think removes reasoning blocks from the reply.
     */
    char local_api_key[512];
    int local_timeout;
    double local_temperature;
    int local_num_ctx;
    int strip_think;

    /*
     * CLI and HTTP calls use default_cloud. MCP has a separate provider setting so it
     * can hand work back to its host. cloud_timeout bounds a CLI invocation in seconds
     * and max_depth limits recursive calls.
     */
    char default_cloud[16];
    char mcp_cloud[16];
    char codex_cmd[1024];
    int cloud_timeout;
    int max_depth;

    /*
     * Cascade compares the local confidence score against a threshold from 0 to 100.
     * Auto routing compares prompt and context bytes against compress_threshold.
     * chunk_chars controls compression chunk size and max_output caps captured
     * subprocess output per stream.
     */
    char default_strategy[32];
    int cascade_threshold;
    size_t compress_threshold;
    size_t chunk_chars;
    size_t max_output;

    /*
     * The HTTP listener uses token for bearer authentication when configured. max_body
     * bounds incoming body bytes and max_conns limits concurrent requests.
     */
    char listen_addr[128];
    int port;
    char token[256];
    size_t max_body;
    int max_conns;

    char loaded_from[1024];
} config;

void config_defaults(config *c);
/* Load from path (or the default location when NULL), then apply env overrides.
 * A missing default file is not an error. Returns 0 on success. */
int config_load(config *c, const char *path, char *err, size_t errlen);
/* Snapshot the selected model and optional features for each request. */
void config_for_request(config *request, const config *server);
/*
 * Set one key; returns 0 on success, -1 for unknown key / bad value.
 */
int config_set(config *c, const char *key, const char *val);
void config_print(const config *c);

#endif
