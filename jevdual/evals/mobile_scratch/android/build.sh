#!/bin/sh
# Only builds a throwaway debug APK. Never targets a device.
set -eu
cd "$(dirname "$0")"
sdk=${ANDROID_HOME:-"$HOME/Library/Android/sdk"}
tools="$sdk/build-tools/36.0.0"
platform="$sdk/platforms/android-36/android.jar"
if [ -n "${JAVA_HOME:-}" ]; then export PATH="$JAVA_HOME/bin:$PATH"; fi
work=$(mktemp -d "${TMPDIR:-/tmp}/footwork-android.XXXXXXXX")
mkdir "$work/classes"
"$tools/aapt2" compile --dir res -o "$work/resources.zip"
"$tools/aapt2" link -I "$platform" --manifest AndroidManifest.xml --java "$work" \
    -o "$work/base.apk" "$work/resources.zip"
javac --release 11 -encoding UTF-8 -cp "$platform" -d "$work/classes" \
    "$work/org/footwork/Scratch/R.java" Board.java
cd "$work"
jar cf input.jar -C classes .
"$tools/d8" --min-api 30 --lib "$platform" --output . input.jar
zip -q base.apk classes.dex
"$tools/zipalign" 4 base.apk aligned.apk
# Random signing key, used once locally. No user keystore is read.
keytool -genkeypair -alias scratch -keystore scratch.p12 -storepass android \
    -dname "CN=Footwork Scratch" -keyalg RSA -validity 2 >/dev/null
"$tools/apksigner" sign --ks scratch.p12 --ks-pass pass:android --out Scratch.apk aligned.apk
rm scratch.p12
"$tools/apksigner" verify Scratch.apk
printf '%s\n' "$work/Scratch.apk"
