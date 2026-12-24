# Sourced by the scripts: keeps model caches and CUDA libraries inside the project.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export HF_HOME="$ROOT/models/hf"
export HF_HUB_DISABLE_TELEMETRY=1
SITE="$(echo "$ROOT"/server/.venv/lib/python*/site-packages)"
export LD_LIBRARY_PATH="$SITE/nvidia/cublas/lib:$SITE/nvidia/cudnn/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PORT="${PORT:-7860}"
