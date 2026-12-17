#!/bin/bash
set -eu
cd /home/g6/EngineX
exec rsync -rt --inplace --chmod=D750,F640 --include='*.log' --exclude='*' -e "ssh -i /home/g6/bda-g6/sync-key -o UserKnownHostsFile=/home/g6/bda-g6/known_hosts -o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=8" data/logs/scraper/ enginexsync@192.168.136.204:scraper/
