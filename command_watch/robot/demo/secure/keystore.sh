#!/usr/bin/env bash
# A real SROS 2 keystore for the demo: keystore.sh KEYSTORE [open]. "open" lets programs without a key take part.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd) keys=$1
ros2 security create_keystore "$keys"
# base: the robot. nav: the approved node. other: some other program on the robot. As usual, each may use every topic.
for enclave in /base /nav /other /lox; do ros2 security create_enclave "$keys" "$enclave"; done
ros2 security create_permission "$keys" /lox "$here/lox_enclave.xml"
if [ "${2:-}" = open ]; then
  cd "$keys/enclaves"
  sed -i -e 's/<allow_unauthenticated_participants>false/<allow_unauthenticated_participants>true/' \
    -e 's/_kind>\(SIGN\|ENCRYPT\)</_kind>NONE</' -e 's/<\(enable_[a-z_]*\)>true/<\1>false/' governance.xml
  openssl smime -sign -text -in governance.xml -out governance.p7s \
    -signer ../public/permissions_ca.cert.pem -inkey ../private/permissions_ca.key.pem
fi
