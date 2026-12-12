#!/usr/bin/env bash
# Deterministic orchestration for the Nanopublication Skill.
# Stage 3 drafting and Stage 4 evidence selection are performed by the Skill Agent.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CASE=/input/case.json
TASK=/input/task.md
WORK=/app/work
OUTPUT=/app/output/result.json
PDF=""
SKILL_VERSION=nanopub-deterministic-1.0.0
MAX_CHARS=3000
WAIT_SECONDS=0
CALL_STAGE=""
REQUEST_ID=""

usage() {
  cat <<'EOF'
Usage: run_pipeline.sh COMMAND [OPTIONS]

Commands:
  init         Stage 0: parse dynamic output_contract; immediately write result skeleton
  extract      Stage 1: PDF extraction with pymupdf -> pypdf -> pdftotext fallback
  prepare      Stage 2: write chunks.jsonl and Stage 3 agent instructions
  merge        Stage 3 postprocessing: merge agent drafts, semantic IDs, real provenance
  bind         Stage 4 preflight: require/read evidence_bindings.jsonl; do not verify yet
  verify       Stage 4: literal evidence verification and retry queue
  qc           Stage 5: deterministic QC and deduplication
  finalize     Stage 6: apply contract_values.json, export result/report/map/manifest
  validate     Independently validate result structure, contract, IDs, and offsets
  record-call  Record one REAL completed agent model request (--stage 3|4|5 required)
  all          Run deterministic stages; stop/wait for agent files when necessary
  help         Show this help

Options (defaults are the runtime contract paths):
  --case PATH             Input case JSON [/input/case.json]
  --task PATH             Input task Markdown [/input/task.md]
  --work DIR              Work artifacts [/app/work]
  --output PATH           Result JSON [/app/output/result.json]
  --pdf PATH              Input PDF; otherwise discovered from case/run context
  --skill-version TEXT    Version used for deterministic run/provenance IDs
  --max-chars N           Maximum Stage 2 chunk characters [3000]
  --wait-seconds N        In all, wait up to N seconds for each missing agent file [0]
  --stage N               Model stage for record-call: 3, 4, or 5
  --request-id TEXT       Optional real request correlation ID for record-call
  -h, --help              Show this help

Agent handoff (there are intentionally no automatic/LLM API calls):
  1. After prepare, read $WORK/chunks.jsonl and write $WORK/assertion_drafts/*.jsonl.
     Each nonempty line: {"assertion": {...}}. Run record-call --stage 3 after each
     actual model response. Then run merge.
  2. After merge, read $WORK/stage4_request.json and assertions.jsonl. Select exact
     source quotes and write $WORK/evidence_bindings.jsonl. Run record-call --stage 4
     after each actual model response. Then run bind and verify.
  3. Run qc. Optionally provide $WORK/contract_values.json, then finalize + validate.

`all` exits 3 while an agent file is absent (unless --wait-seconds allows it to
appear); exits 4 for NO_TEXT_LAYER. It never synthesizes model output. Quotes are
verified but never rewritten. Run every script with --help for script-specific I/O.
EOF
}

if [[ $# -eq 0 ]]; then
  COMMAND=all
else
  COMMAND=$1
  shift || true
fi
if [[ "$COMMAND" == "-h" || "$COMMAND" == "--help" || "$COMMAND" == "help" ]]; then
  usage
  exit 0
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --case) [[ $# -ge 2 ]] || { echo "ERROR: --case needs a value" >&2; exit 2; }; CASE=$2; shift 2 ;;
    --task) [[ $# -ge 2 ]] || { echo "ERROR: --task needs a value" >&2; exit 2; }; TASK=$2; shift 2 ;;
    --work) [[ $# -ge 2 ]] || { echo "ERROR: --work needs a value" >&2; exit 2; }; WORK=$2; shift 2 ;;
    --output) [[ $# -ge 2 ]] || { echo "ERROR: --output needs a value" >&2; exit 2; }; OUTPUT=$2; shift 2 ;;
    --pdf) [[ $# -ge 2 ]] || { echo "ERROR: --pdf needs a value" >&2; exit 2; }; PDF=$2; shift 2 ;;
    --skill-version) [[ $# -ge 2 ]] || { echo "ERROR: --skill-version needs a value" >&2; exit 2; }; SKILL_VERSION=$2; shift 2 ;;
    --max-chars) [[ $# -ge 2 ]] || { echo "ERROR: --max-chars needs a value" >&2; exit 2; }; MAX_CHARS=$2; shift 2 ;;
    --wait-seconds) [[ $# -ge 2 ]] || { echo "ERROR: --wait-seconds needs a value" >&2; exit 2; }; WAIT_SECONDS=$2; shift 2 ;;
    --stage) [[ $# -ge 2 ]] || { echo "ERROR: --stage needs a value" >&2; exit 2; }; CALL_STAGE=$2; shift 2 ;;
    --request-id) [[ $# -ge 2 ]] || { echo "ERROR: --request-id needs a value" >&2; exit 2; }; REQUEST_ID=$2; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if ! [[ "$WAIT_SECONDS" =~ ^[0-9]+$ ]]; then
  echo "ERROR: --wait-seconds must be a nonnegative integer" >&2
  exit 2
fi

py() {
  python3 "$SCRIPT_DIR/$1" "${@:2}"
}

stage() {
  py pipeline.py stage --work "$WORK" --stage "$1" --name "$2" --status partial --reason "$3"
}

set_waiting() {
  # Waiting must not mark Stage 3/4 completed and must not increment model calls.
  py pipeline.py status --work "$WORK" --status partial --reason "$1" || true
}

resolve_pdf() {
  if [[ -n "$PDF" ]]; then
    printf '%s\n' "$PDF"
    return
  fi
  if [[ -f "$WORK/run_context.json" ]]; then
    python3 - "$WORK/run_context.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding='utf-8') as f:
    value = json.load(f).get('pdf_path')
if value:
    print(value)
PY
  fi
}

do_init() {
  mkdir -p -- "$WORK" "$(dirname -- "$OUTPUT")"
  local args=(init --case "$CASE" --task "$TASK" --work "$WORK" --output "$OUTPUT" --skill-version "$SKILL_VERSION")
  if [[ -n "$PDF" ]]; then args+=(--pdf "$PDF"); fi
  py pipeline.py "${args[@]}"
}

do_extract() {
  local effective_pdf
  effective_pdf="$(resolve_pdf)"
  if [[ -z "$effective_pdf" || ! -f "$effective_pdf" ]]; then
    echo "ERROR: PDF unavailable; use --pdf PATH or a local case material path" >&2
    py pipeline.py stage --work "$WORK" --stage 1 --name pdf \
      --status cannot_determine --reason PDF_UNAVAILABLE || true
    return 4
  fi
  local rc=0
  py pdf_extract.py --pdf "$effective_pdf" --work "$WORK" || rc=$?
  if [[ $rc -eq 0 ]]; then
    stage 1 pdf STAGE_1_PDF_EXTRACTED
  elif [[ $rc -eq 4 && -f "$WORK/run_context.json" ]]; then
    py pipeline.py stage --work "$WORK" --stage 1 --name pdf \
      --status cannot_determine --reason NO_TEXT_LAYER || true
  fi
  return "$rc"
}

do_prepare() {
  local rc=0
  py pipeline.py prepare --work "$WORK" --max-chars "$MAX_CHARS" || rc=$?
  if [[ $rc -eq 0 ]]; then
    stage 2 chunking STAGE_2_CHUNKS_READY
  elif [[ $rc -eq 4 ]]; then
    set_waiting NO_TEXT_LAYER
    py pipeline.py status --work "$WORK" --status cannot_determine --reason NO_TEXT_LAYER || true
  fi
  return "$rc"
}

do_merge() {
  py pipeline.py merge --work "$WORK"
  stage 3 assertion_merge STAGE_3_DRAFTS_MERGED
  echo "Agent next: create $WORK/evidence_bindings.jsonl using exact source quotes; record real Stage 4 calls." >&2
}

do_bind() {
  py pipeline.py bind --work "$WORK"
  echo "Binding preflight complete. Verification is a separate mandatory step." >&2
}

do_verify() {
  py verify_evidence.py \
    --assertions "$WORK/bound_assertions.jsonl" \
    --corpus "$WORK/verification_corpus.txt" \
    --paragraphs "$WORK/paragraphs.jsonl" \
    --output "$WORK/verified_assertions.jsonl" \
    --report "$WORK/verification_report.json" \
    --retry-queue "$WORK/retry_queue.jsonl"
  stage 4 evidence_verification STAGE_4_EVIDENCE_VERIFIED_OR_RETRIED
}

do_qc() {
  py qc_check.py --assertions "$WORK/verified_assertions.jsonl" \
    --output "$WORK/qc_assertions.jsonl" --report "$WORK/qc_report.json"
  stage 5 qc_deduplication STAGE_5_QC_COMPLETE
}

do_finalize() {
  py pipeline.py finalize --work "$WORK"
}

do_validate() {
  py validate_result.py --result "$OUTPUT" --case "$CASE" \
    --contract "$WORK/output_contract.json" --work "$WORK"
}

have_drafts() {
  [[ -n "$(find "$WORK/assertion_drafts" -maxdepth 1 -type f -name '*.jsonl' -print -quit 2>/dev/null)" ]]
}

wait_drafts() {
  local start=$SECONDS
  until have_drafts; do
    if (( SECONDS - start >= WAIT_SECONDS )); then
      echo "WAITING: Stage 3 Skill Agent must write $WORK/assertion_drafts/*.jsonl (one assertion per line)." >&2
      echo "No automatic model request was made. After the real response, run record-call --stage 3 and rerun all/merge." >&2
      set_waiting AWAITING_ASSERTION_DRAFTS
      return 3
    fi
    sleep 1
  done
}

wait_bindings() {
  local start=$SECONDS
  until [[ -f "$WORK/evidence_bindings.jsonl" ]]; do
    if (( SECONDS - start >= WAIT_SECONDS )); then
      echo "WAITING: Stage 4 Skill Agent must write $WORK/evidence_bindings.jsonl with exact quotes." >&2
      echo "No automatic model request was made. After the real response, run record-call --stage 4 and rerun all/bind." >&2
      set_waiting AWAITING_EVIDENCE_BINDINGS
      return 3
    fi
    sleep 1
  done
}

case "$COMMAND" in
  init) do_init ;;
  extract) do_extract ;;
  prepare) do_prepare ;;
  merge) do_merge ;;
  bind) do_bind ;;
  verify) do_verify ;;
  qc) do_qc ;;
  finalize) do_finalize ;;
  validate) do_validate ;;
  record-call)
    if [[ "$CALL_STAGE" != "3" && "$CALL_STAGE" != "4" && "$CALL_STAGE" != "5" ]]; then
      echo "ERROR: record-call requires --stage 3, 4, or 5 after a REAL model request" >&2
      exit 2
    fi
    args=(record-call --work "$WORK" --stage "$CALL_STAGE")
    if [[ -n "$REQUEST_ID" ]]; then args+=(--request-id "$REQUEST_ID"); fi
    py pipeline.py "${args[@]}"
    ;;
  all)
    do_init
    do_extract
    do_prepare
    wait_drafts
    do_merge
    wait_bindings
    do_bind
    do_verify
    do_qc
    do_finalize
    do_validate
    ;;
  *) echo "ERROR: unknown command: $COMMAND" >&2; usage >&2; exit 2 ;;
esac
