#!/bin/sh

cd "$(dirname "$0")"
konsole --hold -e bash -c "./backuptool run -p -r; echo '>>>> DONE. You can now close this. <<<<' >&2"
