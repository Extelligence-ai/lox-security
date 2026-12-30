#!/usr/bin/env bash
# Run by ../hardware.sh in a container: softhsm | tpm. The key of the enclave /nav moves from its file into the module.
set -euo pipefail
export PYTHONPATH=/lox PYTHONDONTWRITEBYTECODE=1
set +u; source /opt/ros/jazzy/setup.bash; set -u
check() { python3 -m lox_command_watch check --keystore /keys || true; }
say() { printf '\n== %s\n' "$*"; }
nav=/keys/enclaves/nav
ros2 security create_keystore /keys >/dev/null
for enclave in /nav /base; do ros2 security create_enclave /keys "$enclave" >/dev/null; done
[ "$1" = tpm ] || { say "What sros2 makes by default"; check; }
chmod 700 /keys; mv /keys/private /root/ca # on a real robot the CA's key never gets there

export FASTDDS_PKCS11_PIN=1234
if [ "$1" = softhsm ]; then
  PKCS11_PROVIDER=$(ls /usr/lib/*/softhsm/libsofthsm2.so)
  openssl pkcs8 -topk8 -nocrypt -in $nav/key.pem -out /root/nav.p8
  softhsm2-util --init-token --free --label robot --pin 1234 --so-pin 5678 >/dev/null
  softhsm2-util --import /root/nav.p8 --token robot --label nav --id 01 --pin 1234 >/dev/null
else
  mkdir -p /tpm /run/dbus; mkdir -m 700 /store
  swtpm socket --tpm2 --tpmstate dir=/tpm --server type=tcp,port=2321 --ctrl type=tcp,port=2322 \
    --flags not-need-init,startup-clear --daemon
  dbus-daemon --system --fork
  tpm2-abrmd --allow-root --tcti=swtpm:host=localhost,port=2321 >/dev/null 2>&1 &
  sleep 3
  export TPM2TOOLS_TCTI=tabrmd:bus_type=system TPM2_PKCS11_TCTI=tabrmd:bus_type=system TPM2_PKCS11_STORE=/store
  PKCS11_PROVIDER=$(ls /usr/lib/*/libtpm2_pkcs11.so.1)
  tpm2_ptool init --path /store >/dev/null
  tpm2_ptool addtoken --pid=1 --label=robot --userpin=1234 --sopin=5678 --path /store
  tpm2_ptool import --label=robot --key-label=nav --userpin=1234 --privkey=$nav/key.pem --algorithm=ecc --path /store >/dev/null
fi
export PKCS11_PROVIDER
mv $nav/key.pem /root/nav.pem
echo 'pkcs11:token=robot;object=nav;type=private' > $nav/key.p11
mv /keys/enclaves/base/key.pem /root/base.pem; say "With the key of /nav in the module ($1)"; check
mv /root/base.pem /keys/enclaves/base/key.pem

export ROS_SECURITY_ENABLE=true ROS_SECURITY_STRATEGY=Enforce ROS_SECURITY_KEYSTORE=/keys
talk() { # does the robot hear a program that has the key of /nav?
  ROS_SECURITY_ENCLAVE_OVERRIDE=/base python3 demo/robot.py >/dev/null 2>&1 & local robot=$!
  sleep 2
  ROS_SECURITY_ENCLAVE_OVERRIDE=/nav timeout 20 python3 demo/rogue.py collision_monitor 1 >/tmp/said 2>&1 || true
  kill $robot; wait $robot 2>/dev/null || true
  if grep -q '"reached_robot": true' /tmp/said; then echo "$1: joined, and the robot heard it"; return 0; fi
  echo "$1: did not join: $(grep -m1 -oE 'could not find all security files|Error opening the private key[^(]*|The private key was not found' /tmp/said || tail -1 /tmp/said)"; return 1
}
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
talk "Fast DDS, key in the module, PIN from FASTDDS_PKCS11_PIN"
! FASTDDS_PKCS11_PIN=0000 talk "Fast DDS, wrong PIN"
[ "$1" = softhsm ] || exit 0
echo "not a key" > $nav/key.pem
talk "Fast DDS, with a useless key.pem beside key.p11"
rm $nav/key.pem
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
! talk "Cyclone DDS, key in the module"
cp /root/nav.pem $nav/key.pem
talk "Cyclone DDS, with key.pem beside key.p11"
check
