#!/bin/bash
# Pipeline orchestrator: Load data and run models
#
# This script runs the complete data pipeline:
# 1. Load CSVs into DuckDB base tables
# 2. Run SQL models (staging → intermediate → marts)
# 3. Export all models to output/{stg/int/mart}/ (base schemas skipped)
#
# Usage: ./run_pipeline.sh [options]
#   --skip-load     Skip the data loading step
#   --skip-models   Skip the model execution step
#   --skip-export   Skip the export step
#   --workers N     Number of parallel workers for all steps (default: 8)
#   --export-limit N Limit number of rows exported per CSV (default: 50, use --no-export-limit for all rows)
#   --no-export-limit Export all rows (no limit) for CSV exports
#   --help          Show this help message

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Script directory - the pipeline script is in the project root
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_DIR="$PROJECT_ROOT/scripts"

# Flags
SKIP_LOAD=false
SKIP_MODELS=false
SKIP_EXPORT=false
NUM_WORKERS=8
EXPORT_LIMIT=""
NO_EXPORT_LIMIT=false

# Parse command line arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --skip-load|--skip_load)
            SKIP_LOAD=true
            shift
            ;;
        --skip-models|--skip_models)
            SKIP_MODELS=true
            shift
            ;;
        --skip-export|--skip_export)
            SKIP_EXPORT=true
            shift
            ;;
        --workers)
            if [[ -z "$2" ]] || [[ "$2" =~ ^- ]]; then
                echo -e "${RED}Error: --workers requires a number${NC}"
                exit 1
            fi
            NUM_WORKERS="$2"
            shift 2
            ;;
        --export-limit)
            if [[ -z "$2" ]] || [[ "$2" =~ ^- ]]; then
                echo -e "${RED}Error: --export-limit requires a number${NC}"
                exit 1
            fi
            EXPORT_LIMIT="$2"
            shift 2
            ;;
        --no-export-limit)
            NO_EXPORT_LIMIT=true
            shift
            ;;
        --help)
            head -n 16 "$0" | tail -n 12
            exit 0
            ;;
        *)
            echo -e "${RED}Unknown option: $1${NC}"
            echo "Use --help for usage information"
            exit 1
            ;;
    esac
done

# Function to print section headers
print_section() {
    echo ""
    echo -e "${BLUE}═══════════════════════════════════════════════════════════════${NC}"
    echo -e "${BLUE}$1${NC}"
    echo -e "${BLUE}═══════════════════════════════════════════════════════════════${NC}"
}

# Function to print step headers
print_step() {
    echo ""
    echo -e "${GREEN}→ $1${NC}"
}

# Function to check if a command exists
check_command() {
    if ! command -v "$1" &> /dev/null; then
        echo -e "${RED}Error: $1 is not installed or not in PATH${NC}"
        exit 1
    fi
}

# Check prerequisites
print_section "Checking Prerequisites"
check_command python3

# Check if duckdb Python package is available
print_step "Checking Python dependencies"
if python3 -c "import duckdb" 2>/dev/null; then
    echo -e "${GREEN}✓ DuckDB Python package is available${NC}"
else
    echo -e "${RED}✗ DuckDB Python package is not installed${NC}"
    echo -e "${YELLOW}  Install it with: pip3 install duckdb${NC}"
    exit 1
fi

# Change to project root
cd "$PROJECT_ROOT"

# Step 1: Load data into DuckDB
if [ "$SKIP_LOAD" = false ]; then
    print_section "Step 1: Loading Data into DuckDB"
    print_step "Running load_data.py with $NUM_WORKERS workers"
    
    if python3 "$SCRIPTS_DIR/load_data.py" --workers "$NUM_WORKERS"; then
        echo -e "${GREEN}✓ Data loading completed successfully${NC}"
    else
        echo -e "${RED}✗ Data loading failed${NC}"
        exit 1
    fi
else
    echo -e "${YELLOW}⏭ Skipping data loading (--skip-load)${NC}"
fi

# Step 2: Clear model schemas (stg, int, mart) before rebuilding
if [ "$SKIP_MODELS" = false ]; then
    print_section "Step 2: Running SQL Models"
    print_step "Clearing existing model schemas (stg, int, mart)"
    
    if python3 "$SCRIPTS_DIR/export_model.py" clear-schemas --db "$PROJECT_ROOT/data.duckdb" --force; then
        echo -e "${GREEN}✓ Cleared existing model schemas${NC}"
    else
        echo -e "${YELLOW}⚠ Warning: Could not clear schemas (may not exist yet)${NC}"
    fi
    
    print_step "Running run_models.py with $NUM_WORKERS workers"
    
    if python3 "$SCRIPTS_DIR/run_models.py" --num-threads "$NUM_WORKERS"; then
        echo -e "${GREEN}✓ Model execution completed successfully${NC}"
    else
        echo -e "${RED}✗ Model execution failed${NC}"
        exit 1
    fi
else
    echo -e "${YELLOW}⏭ Skipping model execution (--skip-models)${NC}"
fi

# Step 3: Export all models
if [ "$SKIP_EXPORT" = false ]; then
    print_section "Step 3: Exporting All Models"
    print_step "Running export_model.py export-all with $NUM_WORKERS workers"
    
    # Build export command with optional limit flags
    EXPORT_CMD="python3 \"$SCRIPTS_DIR/export_model.py\" export-all --db \"$PROJECT_ROOT/data.duckdb\" --workers \"$NUM_WORKERS\""
    if [ "$NO_EXPORT_LIMIT" = true ]; then
        EXPORT_CMD="$EXPORT_CMD --no-limit"
    elif [ -n "$EXPORT_LIMIT" ]; then
        EXPORT_CMD="$EXPORT_CMD --limit \"$EXPORT_LIMIT\""
    fi
    
    if eval "$EXPORT_CMD"; then
        echo -e "${GREEN}✓ Model export completed successfully${NC}"
    else
        echo -e "${RED}✗ Model export failed${NC}"
        exit 1
    fi
else
    echo -e "${YELLOW}⏭ Skipping model export (--skip-export)${NC}"
fi

# Success message
print_section "Pipeline Complete"
echo -e "${GREEN}✓ All steps completed successfully!${NC}"
echo ""
echo "Database: $PROJECT_ROOT/data.duckdb"
echo "Models: $PROJECT_ROOT/models/"
echo "Exports: $PROJECT_ROOT/output/{stg,int,mart}/"

