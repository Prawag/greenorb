#!/bin/bash
set -e
export LIVE_URL="$DATABASE_URL"
sudo systemctl start postgresql.service; sleep 3
sudo -u postgres psql -qc "CREATE ROLE rehearsal SUPERUSER LOGIN PASSWORD 'rehearsal'"; sudo -u postgres createdb -O rehearsal rehearsal
export DATABASE_URL="postgresql://rehearsal:rehearsal@localhost:5432/rehearsal"
cd ../Backend; npm ci --omit=dev --ignore-scripts >/dev/null 2>&1; node scripts/migrate.js 2>&1 | tail -1 | cut -c1-200
cd ../worker; python scratch/copy_live.py
python scratch/trial.py audit
python -m greenorb_worker again --pages "${1:-40}" --minutes 20 --apply 2>&1 | grep -v INFO
python scratch/trial.py again
python -m greenorb_worker spot --sample 30 | grep -v "^- "
