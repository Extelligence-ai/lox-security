# A whole robot computer with systemd in one container, for demo/machine.sh. For tests only.
FROM ros:jazzy-ros-core@sha256:885b17f20c86b1217a9d4f4caee65069828fa0141d8d64e1bb3b85fa8af61765
RUN apt-get update && apt-get install -y --no-install-recommends systemd && rm -rf /var/lib/apt/lists/* \
  && ln -sf /lib/systemd/system/multi-user.target /etc/systemd/system/default.target \
  && printf '#!/bin/sh\n. /opt/ros/jazzy/setup.sh\nexport PYTHONPATH=/lox:$PYTHONPATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ROS_LOG_DIR=/tmp/ros\nexec "$@"\n' > /usr/local/bin/ros-env \
  && chmod +x /usr/local/bin/ros-env
COPY robot-base.service nav.service /etc/systemd/system/
RUN systemctl enable robot-base nav
WORKDIR /lox
STOPSIGNAL SIGRTMIN+3
ENTRYPOINT ["/lib/systemd/systemd"]
