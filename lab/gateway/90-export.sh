#!/bin/sh
# Lab only: fills the "customer export" (export.conf) with 60 MB of noise when the gateway starts.
mkdir -p /srv/rest/export
head -c 62914560 /dev/urandom > /srv/rest/export/customers.csv
