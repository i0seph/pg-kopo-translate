#!/bin/bash

# PostgreSQL 19 Branch PO Files Download Script
BASE_URL="https://babel.postgresql.org/po-19-branch"

echo "Downloading PostgreSQL 19 Branch -ko.po files..."
echo ""

# ecpg
curl -OLJ "${BASE_URL}/ecpg-ko.po"
# ecpplib  
curl -OLJ "${BASE_URL}/ecpglib-ko.po"

# initdb
curl -OLJ "${BASE_URL}/initdb-ko.po"

# libpq
curl -OLJ "${BASE_URL}/libpq-ko.po"

# pg_amcheck
curl -OLJ "${BASE_URL}/pg_amcheck-ko.po"

# pg_archivecleanup
curl -OLJ "${BASE_URL}/pg_archivecleanup-ko.po"

# pg_basebackup
curl -OLJ "${BASE_URL}/pg_basebackup-ko.po"

# pg_checksums
curl -OLJ "${BASE_URL}/pg_checksums-ko.po"

# pg_combinebackup
curl -OLJ "${BASE_URL}/pg_combinebackup-ko.po"

# pg_config
curl -OLJ "${BASE_URL}/pg_config-ko.po"

# pg_controldata
curl -OLJ "${BASE_URL}/pg_controldata-ko.po"

# pg_ctl
curl -OLJ "${BASE_URL}/pg_ctl-ko.po"

# pg_dump
curl -OLJ "${BASE_URL}/pg_dump-ko.po"

# pg_resetwal
curl -OLJ "${BASE_URL}/pg_resetwal-ko.po"

# pg_rewind
curl -OLJ "${BASE_URL}/pg_rewind-ko.po"

# pg_test_fsync
curl -OLJ "${BASE_URL}/pg_test_fsync-ko.po"

# pg_test_timing
curl -OLJ "${BASE_URL}/pg_test_timing-ko.po"

# pg_upgrade
curl -OLJ "${BASE_URL}/pg_upgrade-ko.po"

# pg_verifybackup
curl -OLJ "${BASE_URL}/pg_verifybackup-ko.po"

# pg_waldump
curl -OLJ "${BASE_URL}/pg_waldump-ko.po"

# pg_walsummary
curl -OLJ "${BASE_URL}/pg_walsummary-ko.po"

# pgscripts
curl -OLJ "${BASE_URL}/pgscripts-ko.po"

# plperl
curl -OLJ "${BASE_URL}/plperl-ko.po"

# plpgsql
curl -OLJ "${BASE_URL}/plpgsql-ko.po"

# plpython
curl -OLJ "${BASE_URL}/plpython-ko.po"

# pltcl
curl -OLJ "${BASE_URL}/pltcl-ko.po"

# postgres
curl -OLJ "${BASE_URL}/postgres-ko.po"

# psql
curl -OLJ "${BASE_URL}/psql-ko.po"

echo ""
echo "Download complete!"
