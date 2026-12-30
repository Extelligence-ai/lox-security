# Third-party notices

Lox's own code is licensed under Apache-2.0; see [LICENSE](LICENSE). This repository contains no third-party code,
except short ROS 2 message definitions in `bagel_addon/addon/tests/conftest.py` (from ROS 2, Apache-2.0).
Installing or running it downloads other projects, which keep their own licences:

| Part | Installs | Licences |
|---|---|---|
| Release Proof | `tuf`, `securesystemslib`, `cryptography` and what they need (`uv.lock`) | MIT, Apache-2.0, BSD, MIT-0, PSF-2.0 |
| Lox for Bagel | `bagel-mcp`, `mcp` and what they need (`bagel_addon/addon/uv.lock`) | Mostly MIT, BSD and Apache-2.0. `certifi` is MPL-2.0. The Linux builds of `numpy` include the GCC runtime library (GPL-3.0 with the GCC runtime exception) |
| Command Watch | `PyYAML`. It also uses the ROS 2 already on the robot | MIT; ROS 2's client library and messages are Apache-2.0 |
| Development only | `pytest`, `ruff`, `pre-commit`, `pip-audit` and what they need (`uv.lock`) | Mostly MIT, BSD and Apache-2.0. `certifi` is MPL-2.0 |
| Tests and demos | The Docker images `ros:jazzy-ros-core` and `registry:2` | Many, including GPL and LGPL system programs |

Lox does not include or redistribute any of these. **If you publish an image or installer that contains them, their
conditions apply to you**, including the source-code terms of GPL and LGPL packages in the base image.
