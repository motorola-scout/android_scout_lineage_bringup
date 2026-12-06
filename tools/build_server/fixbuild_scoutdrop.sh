#!/bin/bash
# Release build with Scout Drop enabled (SCOUT_SCOUTDROP=true).
export SCOUT_SCOUTDROP=true
exec bash ~/scout_build/fixbuild.sh
