#!/bin/sh
# Bundle this add-on into dist/notifyAll-<version>.nvda-addon, the format
# Linda's add-on manager installs.
set -e
version=$(sed -n 's/^version[[:space:]]*=[[:space:]]*//p' manifest.ini | tr -d '\r')
if [ -z "$version" ]; then
	echo "cannot read version from manifest.ini" >&2
	exit 1
fi
mkdir -p dist
rm -f "dist/notifyAll-${version}.nvda-addon"
zip -q -r "dist/notifyAll-${version}.nvda-addon" manifest.ini globalPlugins -x '*__pycache__*'
echo "dist/notifyAll-${version}.nvda-addon"
