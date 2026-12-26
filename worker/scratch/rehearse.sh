#!/bin/bash
# Scratch: do the whole update on a copy of the live database on this machine: migration, checks, signals, then read the site.
set -e
export LIVE_URL="$DATABASE_URL"
sudo systemctl start postgresql.service; sleep 3
sudo -u postgres psql -qc "CREATE ROLE rehearsal SUPERUSER LOGIN PASSWORD 'rehearsal'" ; sudo -u postgres createdb -O rehearsal rehearsal
export DATABASE_URL="postgresql://rehearsal:rehearsal@localhost:5432/rehearsal"
sudo -u postgres psql -Atc "select version()" | cut -c1-40
cd ../Backend; npm ci --omit=dev --ignore-scripts >/dev/null 2>&1
mv migrations/022_proven_figures.sql /tmp/022.sql; node scripts/migrate.js 2>&1 | tail -2 | cut -c1-300; mv /tmp/022.sql migrations/022_proven_figures.sql
cd ../worker; python scratch/copy_live.py; python scratch/state.py "as live"
cd ../Backend; export ADMIN_TOKEN=rehearsal-token-0123456789abcdefghij NODE_ENV=production PORT=5055 RATE_LIMIT_PER_MIN=1000000 DAILY_DETAIL_LIMIT=1000000 CACHE_TTL_MS=0
T0=$(date +%s); node index.js > /tmp/api.log 2>&1 & 
for i in $(seq 1 90); do curl -sf localhost:5055/api/health >/dev/null && break; sleep 1; done
echo "API up after $(( $(date +%s) - T0 )) s"; grep -iE "migrat|error" /tmp/api.log | cut -c1-200 | head
cd ../worker; python scratch/state.py "after migration 022"
T0=$(date +%s); python -m greenorb_worker audit --apply; echo "audit took $(( $(date +%s) - T0 )) s"; python scratch/state.py "after the checks"
python scratch/assure.py before
T0=$(date +%s); python -m greenorb_worker reflag --apply; echo "reflag took $(( $(date +%s) - T0 )) s"
python scratch/assure.py after
T0=$(date +%s); python -m greenorb_worker audit --apply; echo "second run took $(( $(date +%s) - T0 )) s"
echo "--- a full dry run now: nothing may change"; python scratch/diff_after.py
python -m greenorb_worker second --pages 0 --apply || true
python scratch/state.py "at the end"
cp scratch/was_public.ids /tmp/was_public.txt; python scratch/pub.py
python scratch/flags.py
sudo -u postgres psql -At rehearsal -c "select 'OTHER '||c.name||' '||m.metric||' '||m.fiscal_year||' '||m.value||' '||m.held_reason from esg.metrics m join esg.companies c on c.id=m.company_id where m.held_reason like 'Another report of the company gives%'"
python -m greenorb_worker backup /tmp/copy.zip | tail -2 | cut -c1-200; ls -la /tmp/copy.zip | awk '{print $5}'
python scratch/crawl.py; grep -ciE "error" /tmp/api.log || true; grep -iE "error" /tmp/api.log | cut -c1-200 | sort | uniq -c | head -5
