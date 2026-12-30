"""lox-sign: the owner's signing command. Run it on the signing machine, never on a robot."""

import argparse
import getpass
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from lox_release_proof import content
from lox_release_proof import release as contract
from securesystemslib.signer import CryptoSigner, Key
from tuf.api.exceptions import RepositoryError
from tuf.api.metadata import Metadata, Root, TargetFile, Targets
from tuf.api.serialization.json import JSONSerializer

PASSPHRASE = "LOX_KEY_PASSPHRASE"  # noqa: S105 -- the name of a setting, not a secret
PRETTY = JSONSerializer(compact=False)


def _passphrase(name: str, *, confirm=False) -> bytes:
    value = os.environ.get(PASSPHRASE)
    if value is None:
        value = getpass.getpass(f"Passphrase for {name}: ")
        if confirm and getpass.getpass("Repeat: ") != value:
            raise ValueError("the passphrases differ")
    if not value:
        raise ValueError("a passphrase is required")
    return value.encode()


def _signer(path: Path) -> CryptoSigner:
    try:
        return CryptoSigner(serialization.load_pem_private_key(path.read_bytes(), _passphrase(path.name)))
    except (ValueError, TypeError, UnsupportedAlgorithm) as error:
        raise ValueError(f"cannot open {path}: wrong passphrase or not a key") from error


def _public(path: Path) -> Key:
    value = json.loads(path.read_text())
    return Key.from_dict(value.pop("keyid"), value)


def _create(path: Path, data: bytes, mode: int) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as out:
        out.write(data)


def _expiry(days: int) -> datetime:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0)


def _sign(metadata: Metadata, keys: list) -> None:
    for path in keys:
        metadata.sign(_signer(path), append=True)


def keygen(args) -> None:
    signer = CryptoSigner.generate_ed25519()
    key = serialization.load_pem_private_key(signer.private_bytes, None)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(_passphrase(args.name, confirm=True)),
    )
    _create(Path(args.name + ".pem"), pem, 0o600)
    public = {"keyid": signer.public_key.keyid, **signer.public_key.to_dict()}
    _create(Path(args.name + ".pub.json"), json.dumps(public, indent=1).encode(), 0o644)
    print(f"Wrote {args.name}.pem (private, keep off robots) and {args.name}.pub.json")


def root(args) -> None:
    old = Metadata.from_bytes(args.previous.read_bytes()).signed if args.previous else None
    new = Root(version=old.version + 1 if old else 1, expires=_expiry(args.expires_days))
    for role, paths, threshold in (
        ("root", args.root_key, args.root_threshold),
        ("targets", args.release_key, args.release_threshold),
    ):
        if paths:
            keys = [_public(path) for path in paths]
        elif old:
            keys = [old.keys[keyid] for keyid in old.roles[role].keyids]
        else:
            raise ValueError("the first root needs --root-key and --release-key")
        for key in keys:
            new.add_key(key, role)
        new.roles[role].threshold = threshold or (old.roles[role].threshold if old else 1)
        if new.roles[role].threshold > len(new.roles[role].keyids):
            raise ValueError(f"{role} threshold is higher than its number of keys")
    metadata = Metadata(new)
    _sign(metadata, args.sign)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{new.version}.root.json"
    _create(path, metadata.to_bytes(PRETTY), 0o644)
    print(f"Wrote {path}")


def _container(value: str) -> dict:
    name, _, image = value.partition("=")
    return {"name": name, "image": image}


def _add_commands(containers: list, values: list) -> list:
    for value in values:
        name, _, text = value.partition("=")
        entry = next((item for item in containers if item["name"] == name), None)
        if entry is None or "command" in entry:
            raise ValueError(f"--container-command {name}: give it once, for a --container of that name")
        try:
            command = json.loads(text)
        except ValueError:
            command = None
        if not isinstance(command, list) or not command or not all(isinstance(arg, str) for arg in command):
            raise ValueError(f'--container-command {name}: write it as a JSON list of text, like ["program","arg"]')
        entry["command"] = command
    return containers


def release(args) -> None:
    targets = {}
    if args.files:
        for path, size, sha in content.list_directory(args.files):
            if size is None:
                raise ValueError(f"{path} is a link or special file; use regular files only")
            targets[path] = TargetFile(size, {"sha256": sha}, path)
    lox = {
        "schema": contract.SCHEMA,
        "release_id": args.id,
        "version": args.version,
        "created": datetime.now(timezone.utc).strftime(contract.TIME),
        "robots": args.robot,
        "fleets": args.fleet,
        "containers": _add_commands([_container(value) for value in args.container], args.container_command),
    }
    if args.source_digest:
        lox["source_digest"] = args.source_digest
    metadata = Metadata(
        Targets(
            version=args.sequence,
            expires=_expiry(args.expires_days),
            targets=targets,
            unrecognized_fields={contract.FIELD: lox},
        )
    )
    contract.parse(metadata)  # The same strict rules the robot applies.
    _sign(metadata, args.sign)
    args.out.mkdir(parents=True, exist_ok=True)
    metadata.to_file(str(args.out / "release.json"), PRETTY)
    print(f"Wrote {args.out / 'release.json'}: {len(targets)} files, {len(args.container)} containers")


def sign(args) -> None:
    metadata = Metadata.from_bytes(args.file.read_bytes())
    _sign(metadata, args.key)
    metadata.to_file(str(args.file), PRETTY)
    print(f"{args.file} now has {len(metadata.signatures)} signatures")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lox-sign", description=__doc__, epilog=f"The passphrase is asked for, or read from {PASSPHRASE}."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    sub = commands.add_parser("keygen", help="create an encrypted Ed25519 key")
    sub.add_argument("name", help="writes NAME.pem and NAME.pub.json")
    sub.set_defaults(run=keygen)

    sub = commands.add_parser("root", help="create the first root file, or the next one to change keys")
    sub.add_argument("--previous", type=Path, help="current root; keys not given are carried over")
    sub.add_argument("--root-key", nargs="+", type=Path, default=[], metavar="PUB")
    sub.add_argument("--root-threshold", type=int)
    sub.add_argument("--release-key", nargs="+", type=Path, default=[], metavar="PUB")
    sub.add_argument("--release-threshold", type=int)
    sub.add_argument("--expires-days", type=int, default=730)
    sub.set_defaults(run=root)

    new = commands.add_parser("release", help="sign a release")
    new.add_argument("--id", required=True)
    new.add_argument("--version", required=True)
    new.add_argument("--sequence", required=True, type=int, help="must rise with every release")
    new.add_argument("--robot", action="append", default=[])
    new.add_argument("--fleet", action="append", default=[])
    new.add_argument("--container", action="append", default=[], metavar="NAME=IMAGE@sha256:...")
    new.add_argument(
        "--container-command",
        action="append",
        default=[],
        metavar='NAME=["program","arg"]',
        help="approved start command, entrypoint and arguments, when it is not the image's own",
    )
    new.add_argument("--files", type=Path, help="directory holding exactly the approved files")
    new.add_argument("--expires-days", type=int, default=90)
    new.add_argument("--source-digest", help="digest of the approval record this came from")
    new.set_defaults(run=release)
    for item in (sub, new):
        item.add_argument("--sign", nargs="+", type=Path, default=[], metavar="KEY.pem")
        item.add_argument("--out", type=Path, required=True, metavar="BUNDLE_DIR")

    sub = commands.add_parser("sign", help="add another person's signature to a root or release file")
    sub.add_argument("file", type=Path)
    sub.add_argument("--key", nargs="+", type=Path, required=True, metavar="KEY.pem")
    sub.set_defaults(run=sign)
    return parser


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    try:
        args.run(args)
        return 0
    except (OSError, ValueError, KeyError, RepositoryError) as error:
        print(f"lox-sign: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
