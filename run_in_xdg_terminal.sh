#!/bin/sh

cd "$(dirname "$0")"
xdg-terminal-exec -- "./program/console-pauser ./backuptool run -p -r"
