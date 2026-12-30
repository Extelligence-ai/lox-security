# Privacy policy

Lox is software you run on your own machines. Extelligence does not receive your robot data.

Last updated: December 30, 2026

**The Lox software and plugin.** Command Watch, Release Proof, the Lox for Bagel add-on and the Lox plugin for Claude and Codex run on your hardware. There is
no account, no telemetry and no analytics: Extelligence collects no personal data through them. The plugin contains instructions for your AI agent
and an icon, and no program of its own.

**Robot data.** Lox reads what you point it at: the programs, topics and odometry on the robot's ROS 2 network, the files you name, and what Docker says about
images and containers. It writes its results to the folders and files you choose. While it watches, Command Watch also publishes its findings and
status on the robot's own ROS 2 network, on the topic `/lox/command_watch`, where other programs on that network can read them. Nothing is uploaded
to Extelligence.

**What Lox itself sends elsewhere: alerts, only if you turn them on.** Alerts are off until you give Command Watch an address. It then sends its findings to
that one address: to Slack, a sentence with the robot's name, the topic, the program's name and whether the robot moved, and the time; to other addresses, by
default, the whole finding, which adds details such as connection IDs and speeds. The service at that address handles the data under its own
privacy terms.

**Installing.** Installing Lox downloads it and the packages it needs from PyPI. The plugin tells your agent to do this with `pip`, after asking
you. Installing the plugin itself from this repository downloads it from GitHub. PyPI and GitHub see that request, including your
IP address, under their own privacy terms.

**The AI agent is yours too.** If you use Lox through an AI agent (Claude, Codex or another), its provider sees the questions you ask and what the Lox
commands and tools return, such as program, topic, file and container names, under that provider's privacy terms.

**Lox for Bagel.** The add-on runs [Bagel](https://github.com/Extelligence-ai/bagel) with read-only Lox tools added.
Bagel keeps copies of recording data in its own cache folder on that computer (`~/.cache/bagel`). It also has features of its own that
send data to services you configure: see [Bagel's privacy policy](https://trybagel.com/privacy/).

**How long data is kept.** Extelligence holds nothing from the software. Results stay on your machines until you delete them; Lox does not delete its logs.
What an alert service, an AI provider, PyPI or GitHub received is kept under their terms.

**Changes.** If this policy changes, we update this page and the date above.

Questions: [github.com/Extelligence-ai/lox-security/issues](https://github.com/Extelligence-ai/lox-security/issues). Issues are public, and GitHub stores what
you post there, so leave out personal and robot data.
