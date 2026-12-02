param([string]$Distribution = 'Ubuntu')

# Foreground local service only. No downloads, extraction, pruning or cloud model.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$runtimePath = Join-Path $workspace 'data/models/local-qa-runtime.json'
$runtime = Get-Content -LiteralPath $runtimePath -Raw -Encoding UTF8 | ConvertFrom-Json
$binary = Join-Path $workspace 'data/tools/ollama-cuda/v0.40.19/bin/ollama'
$inventory = Join-Path $workspace 'data/tools/ollama-cuda/v0.40.19/cuda-install.json'
if ((Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash.ToLowerInvariant() -ne $runtime.binary_sha256) {
    throw 'Local model runtime executable does not match the pinned receipt.'
}
if ((Get-FileHash -LiteralPath $inventory -Algorithm SHA256).Hash.ToLowerInvariant() -ne $runtime.cuda_inventory_sha256) {
    throw 'CUDA inventory does not match the pinned receipt.'
}
$linuxRoot = (& wsl.exe -d $Distribution --exec wslpath -a -u $workspace).Trim()
if ($LASTEXITCODE -ne 0 -or -not $linuxRoot.StartsWith('/')) {
    throw 'Cannot resolve the workspace in the requested WSL distribution.'
}
$toolRoot = "$linuxRoot/data/tools/ollama-cuda/v0.40.19"
$configuration = $runtime.configuration
$serviceEnvironment = @(
    "OLLAMA_MODELS=$linuxRoot/data/models/ollama",
    'OLLAMA_HOST=127.0.0.1:11435', 'OLLAMA_NO_CLOUD=1', 'OLLAMA_NOPRUNE=1',
    'OLLAMA_KEEP_ALIVE=24h', 'OLLAMA_NUM_PARALLEL=1', 'OLLAMA_MAX_LOADED_MODELS=1',
    "OLLAMA_GPU_OVERHEAD=$($configuration.gpu_overhead_bytes)",
    'OLLAMA_FLASH_ATTENTION=1', "OLLAMA_KV_CACHE_TYPE=$($configuration.kv_cache_type)",
    'LLAMA_ARG_CACHE_RAM=256',
    "LLAMA_ARG_FIT_TARGET=$($configuration.fit_target_mib)",
    "GGML_BACKEND_PATH=$toolRoot/lib/ollama/cuda_v12/libggml-cuda.so",
    "LD_LIBRARY_PATH=/usr/lib/wsl/lib:$toolRoot/lib/ollama:$toolRoot/lib/ollama/cuda_v12"
)
& wsl.exe -d $Distribution --exec env @serviceEnvironment "$toolRoot/bin/ollama" serve
if ($LASTEXITCODE -ne 0) { throw "Local service exited with code $LASTEXITCODE." }
