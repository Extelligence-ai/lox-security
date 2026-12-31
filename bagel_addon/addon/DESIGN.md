# Lox for Bagel: design

**Question it answers:** can someone ask their AI assistant what happened to a robot, and get an answer backed by Lox
findings and recordings? **Rule:** Lox stays a separate program that works without Bagel.

## How it plugs in

| Option | Change to Bagel | Verdict |
|---|---|---|
| **Start Bagel's own server from our command, after adding our tools to it** | None | **Chosen** |
| Bagel looks for installed add-ons and loads them | About ten lines, a release, and Bagel then runs any package that claims to be an add-on | Better if several add-ons appear |
| An optional extra, `bagel-mcp[lox]` | Packaging change; still needs one of the other two to register tools | Only adds convenience |
| A second, separate server | None | Two installs, and it would need its own recording reader |

`lox-bagel` imports Bagel's server object, adds five tools with Bagel's own annotations, and calls Bagel's own `main`.
The price: `bagel_mcp.server.server`, `.main` and `SourceContext` are not a promised interface. The tests run the real
server over the tool protocol, so a Bagel release that changes them fails there, and at start with a plain message.

Lox does not import, know or need this package. The only contract is a few files (see the README), read and never
written. The tests feed the tools with output from Command Watch's real engine, and the reader with that of the real
`lox-verify` (`release_proof/robot/tests/test_result_contract.py`).

## Trust

| Risk | Answer |
|---|---|
| Names, topics, file names or log lines that instruct the assistant | All text not written by us goes through one function, `mark`: labelled ⟦ ⟧, at most 200 characters, and anything but plain characters escaped, so it cannot close the label, break the line or form a link. Every reply and tool description says it is data. Tests plant such text in every field and check that none appears outside a label |
| The assistant acts on a robot | No Lox tool can. Suggestions are fixed sentences chosen by finding type; none is built from robot text. Bagel's own tools are still in the same session, some can write or subscribe, and a labelled name may still sway a model: keep permission prompts on |
| Reading other files | Tools take no path to Lox files: five fixed names, regular files only, no links. Recordings are named relative to one folder; links and `..` that leave it are refused. Bagel's own tools are not limited this way |
| Network exposure | Standard input and output by default. HTTP listens on 127.0.0.1 only, whatever Bagel's settings say, with no option to change it. It has no login, so every local program can connect |
| Huge or broken files | The newest 16 MiB of a log, 20,000 messages per topic, 500 recordings and 60 s each side; what was left out is said |

## Honest answers

- Findings say who *could* command the robot. Neither Lox nor a recording says which program sent a command, so the
  answer to "who moved it?" always ends with "this does not prove".
- "No findings" is reported together with whether Lox was watching, and since when it was not.
- **Low confidence is said, not hidden.** Such findings are counted apart and listed last, so that many of them cannot
  push a confirmed one off the list. A missing `confidence` means high; a value we do not know is shown as it is, and
  not treated as low.
- **A pass needs proof.** Release Proof writes findings only when something is wrong, so an empty log can mean "fine" or
  "never ran". We read the check's own JSON result (`lox.check_result.v1`) and the time in it; a schema we do not know is no pass. Without it the answer is "unknown"; after 24 hours
  it is "out of date".
- Only the newest check decides the status. If findings are newer than the last recorded result, the pass is withdrawn.

## Limits of this version

One robot per Lox folder. `.mcap` only; only the file that holds the moment is read when a recording is split. Bagel in
Docker is not supported: its containers listen on all addresses. Recordings are Bagel's to parse, including damaged or
hostile ones. The text line of `lox-verify` 0.1.0 is still read when there is no JSON result.
