#!/usr/bin/env bash
# 接着已有任务继续跑训练和导出（数据准备不会重做）。
#
#   ./train/run.sh work/20260101-120000-ab12cd
#   ./train/run.sh work/20260101-120000-ab12cd --set epochs=15
#
# 需要 uvicorn 之外的东西全套：torch / k2 / lhotse / icefall。
set -euo pipefail

job=${1:?用法: train/run.sh <任务目录> [--set key=value ...]}
shift || true

cd "$(dirname "$0")/.."
python -m wake_trainer resume "$job" --stages train,export "$@"