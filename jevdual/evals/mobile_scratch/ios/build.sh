#!/bin/sh
set -eu
cd "$(dirname "$0")"
product=$(mktemp -d "${TMPDIR:-/tmp}/footwork-ios.XXXXXXXX")/Scratch.app
mkdir "$product"
cp Info.plist "$product"
xcrun --sdk iphonesimulator swiftc -swift-version 6 \
    -target "$(uname -m)-apple-ios17.0-simulator" -parse-as-library Scratch.swift -o "$product/Scratch"
codesign --force --sign - "$product"
printf '%s\n' "$product"
