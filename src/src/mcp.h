/*
 * Serve newline-delimited JSON-RPC on standard input and output. The session
 * waits for active tool calls before returning, so cfg must remain valid throughout.
 */
#ifndef HYBRID_MCP_H
#define HYBRID_MCP_H

#include "config.h"

int mcp_main(const config *c);

#endif
