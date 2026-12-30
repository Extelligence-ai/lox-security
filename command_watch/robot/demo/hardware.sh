#!/usr/bin/env bash
# Private keys outside ordinary files: SoftHSM (a PKCS#11 module in software) with both DDS vendors, and a simulated TPM.
# hardware.sh. Downloads packages from Ubuntu and ROS into a throw-away image; one to three minutes.
set -euo pipefail
cd "$(dirname "$0")/.."
image=lox-demo-hardware
trap 'docker image rm -f "$image" >/dev/null 2>&1' EXIT
docker build -q -t "$image" - >/dev/null <<'END'
FROM ros:jazzy-ros-core
RUN apt-get update -qq && apt-get install -y -qq libengine-pkcs11-openssl softhsm2 ros-jazzy-rmw-cyclonedds-cpp \
  swtpm swtpm-tools tpm2-tools tpm2-abrmd libtss2-tcti-tabrmd0 dbus libtpm2-pkcs11-1 libtpm2-pkcs11-tools >/dev/null
END
inside() { docker run --rm --network none -v "$PWD:/lox:ro" -w /lox "$image" bash demo/secure/hardware.sh "$1" 2>&1; }
hsm=$(mktemp) tpm=$(mktemp)
inside softhsm > "$hsm" & a=$!
inside tpm > "$tpm" & b=$!
code=0; wait $a || code=1; wait $b || code=1
cat "$hsm" "$tpm"; rm "$hsm" "$tpm"; exit $code
