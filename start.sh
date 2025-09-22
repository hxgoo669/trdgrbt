#!/bin/bash
# start.sh - help script to run locally
export $(grep -v '^#' .env | xargs) || true
pip install -r requirements.txt
gunicorn agent_executor:app --bind 0.0.0.0:5000 --workers 2 --threads 4 --timeout 60