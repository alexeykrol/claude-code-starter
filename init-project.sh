#!/bin/bash
#
# Claude Code Starter — Installer
# Version: 6.4.1
#
# Public entrypoint for every installation scenario:
# - new project bootstrap (code, content, or hybrid)
# - existing project integration with explicit migration policy
# - legacy framework migration
# - top-up upgrade for partially installed projects
#
# Fresh bootstraps can auto-detect a profile. Existing projects use a policy.
#
# Usage:
#   bash init-project.sh                                     # Detect the installation scenario
#   bash init-project.sh --name "My Project"
#   bash init-project.sh --type code|content|hybrid|auto
#   bash init-project.sh --content-type book|course|knowledge-base|documents|transcripts|mixed
#   bash init-project.sh --mode init                         # Force bootstrap mode
#   bash init-project.sh --mode migrate --adopt /path/to/policy.json --dry-run
#   bash init-project.sh --template /path/to/local/framework
#   bash init-project.sh --dry-run                           # Preview all project changes
#   bash init-project.sh --rollback                          # Reverse latest v6.4 transaction
#

set -euo pipefail

VERSION="${FRAMEWORK_VERSION:-6.4.1}"
REPO="${FRAMEWORK_REPO:-alexeykrol/claude-code-starter}"
ARCHIVE_URL="${FRAMEWORK_ARCHIVE_URL:-https://github.com/${REPO}/releases/download/v${VERSION}/framework.tar.gz}"
FALLBACK_URL="${FRAMEWORK_FALLBACK_URL:-https://codeload.github.com/${REPO}/tar.gz/refs/tags/v${VERSION}}"
GIT_URL="${FRAMEWORK_GIT_URL:-https://github.com/${REPO}.git}"

PROJECT_DIR="$(pwd -P)"
SCRIPT_PATH="${BASH_SOURCE[0]}"
SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd -P)"
TEMP_DIR=""

PROJECT_NAME=""
FORCE_MODE=""
TEMPLATE_PATH=""
PROJECT_TYPE=""
CONTENT_TYPE=""
SPECIAL_MODE=""
DRY_RUN=""
ADOPTION_PATH=""

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info()    { echo -e "${BLUE}ℹ${NC} $1"; }
log_success() { echo -e "${GREEN}✓${NC} $1"; }
log_warning() { echo -e "${YELLOW}⚠${NC} $1"; }
log_error()   { echo -e "${RED}✗${NC} $1"; }

cleanup() {
    if [ -d "$TEMP_DIR" ]; then
        rm -rf "$TEMP_DIR"
    fi
}
trap cleanup EXIT

usage() {
    cat <<'EOF'
Claude Code Starter — Installer

Usage:
  bash init-project.sh [options]

Fresh projects support automatic profile detection. Existing projects require an explicit migration policy.

Options:
  --name "Project Name"     Set the project name for fresh bootstrap
  --type TYPE               Override project type: code, content, hybrid, auto (default: auto)
  --content-type TYPE       Override content type: book, course, knowledge-base,
                            documents, transcripts, mixed
  --mode init               Force bootstrap mode
  --mode migrate            Apply or preview the existing project's migration policy
  --adopt /path/policy.json  Use a migration policy; save it in the project on apply
  --template /path          Use a local framework checkout instead of downloading
  --dry-run                 Print the same project plan without writing any files
  --rollback                Reverse the latest v6.4 transaction (also supports --dry-run)
  --help                    Show this help
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --name|--mode|--template|--type|--content-type|--adopt)
            if [ "$#" -lt 2 ] || [[ "$2" = --* ]]; then
                log_error "Missing value for $1" >&2
                exit 1
            fi
            ;;
    esac
    case "$1" in
        --name)
            PROJECT_NAME="${2:-}"
            shift 2
            ;;
        --mode)
            FORCE_MODE="${2:-}"
            shift 2
            ;;
        --template)
            TEMPLATE_PATH="${2:-}"
            shift 2
            ;;
        --type)
            PROJECT_TYPE="${2:-}"
            shift 2
            ;;
        --content-type)
            CONTENT_TYPE="${2:-}"
            shift 2
            ;;
        --adopt)
            ADOPTION_PATH="$2"
            shift 2
            ;;
        --rollback)
            SPECIAL_MODE="rollback"
            shift
            ;;
        --apply-proposal)
            log_error "--apply-proposal is not supported in v6.4; edit local conflicts manually, then rerun --dry-run." >&2
            exit 1
            ;;
        --force)
            log_error "--force is not supported in v6.4; review and resolve local edits manually." >&2
            exit 1
            ;;
        --dry-run)
            DRY_RUN="--dry-run"
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            log_error "Unknown argument: $1"
            usage
            exit 1
            ;;
    esac
done

download_file() {
    local url="$1"
    local out="$2"

    if command -v curl >/dev/null 2>&1; then
        curl -fsSL "$url" -o "$out"
    elif command -v wget >/dev/null 2>&1; then
        wget -qO "$out" "$url"
    else
        log_error "curl or wget is required to download the framework payload"
        exit 1
    fi
}

has_local_payload_layout() {
    [ -f "$SCRIPT_DIR/scripts/lib/project_transaction.py" ] || { \
        [ -f "$SCRIPT_DIR/scripts/init-project.sh" ] && [ -f "$SCRIPT_DIR/scripts/migrate.sh" ] && \
            [ -d "$SCRIPT_DIR/.claude/rules" ]; }
}

resolve_source_dir() {
    local source_dir=""
    local archive_path=""

    if [ -n "$TEMPLATE_PATH" ]; then
        if [ ! -d "$TEMPLATE_PATH" ]; then
            log_error "Template path not found: $TEMPLATE_PATH" >&2
            exit 1
        fi
        source_dir="$(cd "$TEMPLATE_PATH" && pwd -P)"
    elif has_local_payload_layout; then
        source_dir="$SCRIPT_DIR"
    else
        archive_path="$TEMP_DIR/framework.tar.gz"
        log_info "Standalone launcher detected. Downloading Claude Code Starter payload..." >&2

        if download_file "$ARCHIVE_URL" "$archive_path"; then
            log_success "Downloaded release payload" >&2
            tar -xzf "$archive_path" -C "$TEMP_DIR"
            source_dir="$(find "$TEMP_DIR" -mindepth 1 -maxdepth 2 -type d -exec test -f '{}/scripts/init-project.sh' ';' -print -quit)"
        elif git clone --depth 1 --branch "v${VERSION}" "$GIT_URL" "$TEMP_DIR/payload" >/dev/null 2>&1 && \
            tag_commit="$(git -C "$TEMP_DIR/payload" rev-parse --verify "refs/tags/v${VERSION}^{commit}" 2>/dev/null)" && \
            [ "$(git -C "$TEMP_DIR/payload" rev-parse --verify HEAD)" = "$tag_commit" ]; then
            log_success "Cloned framework payload via git" >&2
            source_dir="$TEMP_DIR/payload"
        else
            log_warning "Release payload unavailable. Trying the v${VERSION} tag archive." >&2
            download_file "$FALLBACK_URL" "$archive_path"
            tar -xzf "$archive_path" -C "$TEMP_DIR"
            source_dir="$(find "$TEMP_DIR" -mindepth 1 -maxdepth 2 -type d -exec test -f '{}/scripts/init-project.sh' ';' -print -quit)"
        fi
    fi

    if [ -z "$source_dir" ] || [ ! -f "$source_dir/scripts/init-project.sh" ] || [ ! -f "$source_dir/scripts/migrate.sh" ] || [ ! -f "$source_dir/scripts/lib/project_transaction.py" ]; then
        log_error "Framework payload is incomplete or predates v6.4." >&2
        exit 1
    fi
    if ! grep -Fxq "VERSION = \"$VERSION\"" "$source_dir/scripts/lib/project_transaction.py"; then
        log_error "Framework payload does not match launcher version $VERSION." >&2
        exit 1
    fi

    if [ "$PROJECT_DIR" = "$source_dir" ]; then
        log_error "You are in the framework repository itself." >&2
        echo "Run this launcher from a target project directory, or copy the file there." >&2
        exit 1
    fi

    echo "$source_dir"
}

build_internal_args() {
    local source_dir="$1"
    INTERNAL_ARGS=("--template" "$source_dir")
    [ -n "$PROJECT_NAME" ]  && INTERNAL_ARGS+=("--name" "$PROJECT_NAME")
    [ -n "$PROJECT_TYPE" ]  && INTERNAL_ARGS+=("--type" "$PROJECT_TYPE")
    [ -n "$CONTENT_TYPE" ]  && INTERNAL_ARGS+=("--content-type" "$CONTENT_TYPE")
    [ -n "$DRY_RUN" ]       && INTERNAL_ARGS+=("$DRY_RUN")
    [ -n "$ADOPTION_PATH" ] && INTERNAL_ARGS+=("--adopt" "$ADOPTION_PATH")
    return 0
}

run_internal_init() {
    local source_dir="$1"
    build_internal_args "$source_dir"
    bash "$source_dir/scripts/init-project.sh" "${INTERNAL_ARGS[@]}"
}

run_internal_migrate() {
    local source_dir="$1"
    shift
    build_internal_args "$source_dir"
    bash "$source_dir/scripts/migrate.sh" "${INTERNAL_ARGS[@]}" "$@"
}

run_special_mode() {
    local source_dir="$1"
    local mode="$2"
    # Rollback uses exactly the same project journal and preflight.
    build_internal_args "$source_dir"
    bash "$source_dir/scripts/migrate.sh" "${INTERNAL_ARGS[@]}" "--$mode"
}

if [ -z "$TEMPLATE_PATH" ] && ! has_local_payload_layout; then
    TEMP_DIR="$(mktemp -d "/tmp/claude-code-starter-XXXXXX")"
fi
SOURCE_DIR="$(resolve_source_dir)"

echo ""
echo -e "${BLUE}Claude Code Starter v${VERSION}${NC}"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
log_info "Target project: $(basename "$PROJECT_DIR")"

# Handle rollback directly — no scenario detection.
if [ -n "$SPECIAL_MODE" ]; then
    log_info "Special mode: $SPECIAL_MODE"
    echo ""
    run_special_mode "$SOURCE_DIR" "$SPECIAL_MODE"
    exit $?
fi

case "$FORCE_MODE" in
    init) run_internal_init "$SOURCE_DIR" ;;
    migrate) run_internal_migrate "$SOURCE_DIR" ;;
    "") run_internal_migrate "$SOURCE_DIR" --mode auto ;;
    *) log_error "Unsupported mode: $FORCE_MODE. Use init or migrate." >&2; exit 1 ;;
esac
