#!/usr/bin/env bash
set -euo pipefail

# The Android SDK platform jar, SDK build-tools directory and signing keystore.
: "${ANDROID_JAR:?Set ANDROID_JAR to the Android SDK platform jar}"
: "${ANDROID_BUILD_TOOLS:?Set ANDROID_BUILD_TOOLS to the SDK build-tools directory}"
: "${APK_KEYSTORE:?Set APK_KEYSTORE to the signing keystore path}"
: "${APK_KEY_ALIAS:?Set APK_KEY_ALIAS to the signing alias}"
: "${APK_STORE_PASSWORD:?Set APK_STORE_PASSWORD in the environment}"

source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
target=${1:-"$source_dir/ADB-Toolkit-Conexion.apk"}
build=$(mktemp -d)
trap 'find "$build" -depth -delete' EXIT
mkdir -p "$build/res/drawable" "$build/java" "$build/classes" "$build/dex"
cp "$source_dir/../assets/logo.png" "$build/res/drawable/logo.png"
aapt2="$ANDROID_BUILD_TOOLS/aapt2"
"$aapt2" compile --dir "$build/res" -o "$build/res.zip"
"$aapt2" link -I "$ANDROID_JAR" --manifest "$source_dir/AndroidManifest.xml" \
    --java "$build/java" -o "$build/unsigned.apk" "$build/res.zip"
javac --release 8 -classpath "$ANDROID_JAR" -d "$build/classes" \
    "$source_dir/ConnectionActivity.java" \
    "$build/java/com/cyaofc/adbtoolkit/companion/R.java"
find "$build/classes" -name '*.class' -print > "$build/classes.list"
"$ANDROID_BUILD_TOOLS/d8" --min-api 30 --lib "$ANDROID_JAR" --output "$build/dex" @"$build/classes.list"
(cd "$build/dex" && zip -q "$build/unsigned.apk" classes.dex)
"$ANDROID_BUILD_TOOLS/zipalign" -f 4 "$build/unsigned.apk" "$build/aligned.apk"
"$ANDROID_BUILD_TOOLS/apksigner" sign --ks "$APK_KEYSTORE" --ks-key-alias "$APK_KEY_ALIAS" \
    --ks-pass env:APK_STORE_PASSWORD --out "$target" "$build/aligned.apk"
"$ANDROID_BUILD_TOOLS/apksigner" verify "$target"
