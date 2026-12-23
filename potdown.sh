#!/bin/bash

# PostgreSQL 19 Branch PO Files Download Script
BASE_URL="https://babel.postgresql.org/po-19-branch"

echo "Downloading PostgreSQL 19 Branch .pot files..."
echo ""

# ecpg
curl -OLJ "${BASE_URL}/ecpg.pot"
# ecpplib  
curl -OLJ "${BASE_URL}/ecpglib.pot"

# initdb
curl -OLJ "${BASE_URL}/initdb.pot"

# libpq
curl -OLJ "${BASE_URL}/libpq.pot"

# pg_amcheck
curl -OLJ "${BASE_URL}/pg_amcheck.pot"

# pg_archivecleanup
curl -OLJ "${BASE_URL}/pg_archivecleanup.pot"

# pg_basebackup
curl -OLJ "${BASE_URL}/pg_basebackup.pot"

# pg_checksums
curl -OLJ "${BASE_URL}/pg_checksums.pot"

# pg_combinebackup
curl -OLJ "${BASE_URL}/pg_combinebackup.pot"

# pg_config
curl -OLJ "${BASE_URL}/pg_config.pot"

# pg_controldata
curl -OLJ "${BASE_URL}/pg_controldata.pot"

# pg_ctl
curl -OLJ "${BASE_URL}/pg_ctl.pot"

# pg_dump
curl -OLJ "${BASE_URL}/pg_dump.pot"

# pg_resetwal
curl -OLJ "${BASE_URL}/pg_resetwal.pot"

# pg_rewind
curl -OLJ "${BASE_URL}/pg_rewind.pot"

# pg_test_fsync
curl -OLJ "${BASE_URL}/pg_test_fsync.pot"

# pg_test_timing
curl -OLJ "${BASE_URL}/pg_test_timing.pot"

# pg_upgrade
curl -OLJ "${BASE_URL}/pg_upgrade.pot"

# pg_verifybackup
curl -OLJ "${BASE_URL}/pg_verifybackup.pot"

# pg_waldump
curl -OLJ "${BASE_URL}/pg_waldump.pot"

# pg_walsummary
curl -OLJ "${BASE_URL}/pg_walsummary.pot"

# pgscripts
curl -OLJ "${BASE_URL}/pgscripts.pot"

# plperl
curl -OLJ "${BASE_URL}/plperl.pot"

# plpgsql
curl -OLJ "${BASE_URL}/plpgsql.pot"

# plpython
curl -OLJ "${BASE_URL}/plpython.pot"

# pltcl
curl -OLJ "${BASE_URL}/pltcl.pot"

# postgres
curl -OLJ "${BASE_URL}/postgres.pot"

# psql
curl -OLJ "${BASE_URL}/psql.pot"

echo ""
echo "Download complete!"
