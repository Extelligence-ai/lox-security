# Keys: setup, rotation and loss

Private keys stay on the owner's side: root keys offline (ideally each with a different person), the release key
on the signing machine. Robots receive only `*.root.json` and `release.json`. Never copy a `.pem` to a robot.

## Setup

    lox-sign keygen root-a; lox-sign keygen root-b; lox-sign keygen root-c; lox-sign keygen release-1
    lox-sign root --root-key root-a.pub.json root-b.pub.json root-c.pub.json --root-threshold 2 \
        --release-key release-1.pub.json --sign root-a.pem root-b.pem --out bundle

Use at least two-of-three root keys: one can then be lost or stolen without losing the fleet. Signers in
different places can each run `lox-sign sign bundle/1.root.json --key root-b.pem`.

## Planned release key change

1. `lox-sign root --previous bundle/1.root.json --release-key release-1.pub.json release-2.pub.json --sign ... --out bundle`
   trusts both keys.
2. Sign the next release with the new key, with a higher sequence, and deliver it to every robot.
3. Issue another root listing only `release-2.pub.json`. That revokes the old key.

Send every root file since the oldest robot's version; robots apply them in order and cannot skip one.

## Release key lost or stolen

1. Issue a new root listing only a replacement key. This is the revocation.
2. Sign the current release again with the new key.
3. Deliver both to every robot. **Until a robot receives the new root it still trusts the old key**, so visit
   offline robots. Afterwards, the running check reports `key-revoked` wherever the old release is still in use.

Replacing every release key at once also clears the robots' rollback floor, which recovers from a thief having
signed an enormous sequence number. This is safe because every older release was signed by a key that is now
refused. If you keep any old key, the floor stays.

## Root key lost or stolen

- **Fewer than the threshold:** issue a new root with a replacement, signed by the remaining keys. Do it at
  once: another loss may be the last you can absorb.
- **Lost so many that the threshold cannot be met:** no remote recovery is possible, by design. Provision
  each robot again by hand: check the robot, remove its state directory, and run `lox-verify init` with a new root.
- **Stolen up to the threshold:** the thief can replace all your keys. Treat the robots as compromised and
  provision them again by hand.

Roots expire too (730 days by default). Issue a new one before then, even with the same keys.
