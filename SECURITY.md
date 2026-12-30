# Security policy

## Reporting a vulnerability

Report it privately through [GitHub's private vulnerability reporting](https://github.com/Extelligence-ai/lox-security/security/advisories/new).
Do not put details in a public issue. If that page does not work, open an issue that only asks for a private channel.

Please say which part and version, what an attacker needs, and how to reproduce it.

There are no numbered releases yet: fixes land on `main`.

## What counts

- A way past a check that [LIMITS.md](LIMITS.md) or a part's DESIGN.md says is made: for example a changed file or an
  untrusted signature that `lox-verify` accepts, or a rollback it misses.
- Text from the robot (program names, topics, file names) that runs code, forges a finding, or escapes its label.
- Lox sending anything to a robot's command topics, or changing what it should only read.
- An alert address, key or passphrase appearing in a log, file or message.
- A way for another computer to reach the Bagel add-on's server.

**Known limits are not vulnerabilities**, but better ways to state or close them are welcome as ordinary issues.
Problems in Bagel, ROS 2 or another dependency belong to that project; tell us if Lox makes them worse.

## Using it safely

- Keep `.pem` files off robots. See [KEYS.md](release_proof/KEYS.md).
- `lox-verify check` needs access to the container engine, which is usually as powerful as root. Run it as its own service.
- Keep a Slack or web address for alerts in a file only the watcher can read. It works like a password.
