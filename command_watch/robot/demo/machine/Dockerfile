# A whole robot computer with systemd in one container, for demo/machine.sh and demo/boot.sh. For tests only.
# Build it from command_watch/robot: docker build -f demo/machine/Dockerfile .
FROM ros:jazzy-ros-core@sha256:885b17f20c86b1217a9d4f4caee65069828fa0141d8d64e1bb3b85fa8af61765
RUN apt-get update && apt-get install -y --no-install-recommends systemd python3-venv && rm -rf /var/lib/apt/lists/* \
  && python3 -m venv --system-site-packages /opt/lox && /opt/lox/bin/pip install -q --no-cache-dir 'tuf>=7.0.1,<8' 'securesystemslib[crypto]>=1.6,<2' \
  && ln -sf /lib/systemd/system/multi-user.target /etc/systemd/system/default.target
COPY demo/machine/ros-env /usr/local/bin/
COPY demo/machine/lox-command-watch demo/machine/lox-verify /opt/lox/bin/
COPY demo/machine/*.service systemd/lox-command-watch.service /etc/systemd/system/
RUN systemctl enable robot-base nav
WORKDIR /lox
STOPSIGNAL SIGRTMIN+3
ENTRYPOINT ["/lib/systemd/systemd"]
