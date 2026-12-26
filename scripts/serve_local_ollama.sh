#!/bin/sh
# Foreground only. No service registration or network-facing listener.
set -eu
export OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1
export OLLAMA_CONTEXT_LENGTH=4096 OLLAMA_NUM_PARALLEL=1
exec ollama serve
