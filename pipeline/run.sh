#!/bin/bash
# Apex Retail Store Intelligence — Batch CV Pipeline Run Script
# Usage: ./pipeline/run.sh

set -e

# Default to environment variables or local data directories
CLIPS_DIR="${CLIPS_DIR:-./data/clips}"
EVENTS_OUTPUT_DIR="${EVENTS_OUTPUT_DIR:-./data/events}"

echo "=========================================================="
echo "Starting Apex Retail CV Batch Processing Pipeline"
echo "Reading clips from: $CLIPS_DIR"
echo "Writing outputs to: $EVENTS_OUTPUT_DIR"
echo "=========================================================="

# Run the python detection pipeline orchestrator
python pipeline/detect.py --clips "$CLIPS_DIR" --output "$EVENTS_OUTPUT_DIR"

echo "=========================================================="
echo "Apex Retail CV Pipeline Batch Executed Successfully!"
echo "=========================================================="
