"""Keys, checked against IDs that Fast DDS and Cyclone DDS really used with an SROS 2 keystore."""

import pytest
from lox_command_watch.identity import OFF, OPEN, PROVEN, Security, key_id, key_id_of, valid

GOVERNANCE = """MIME-Version: 1.0

<dds xmlns:xsi="x">
  <domain_access_rules><domain_rule>
    <domains><id>0</id></domains>
    <allow_unauthenticated_participants>false</allow_unauthenticated_participants>
    <discovery_protection_kind>ENCRYPT</discovery_protection_kind>
    <rtps_protection_kind>SIGN</rtps_protection_kind>
    <topic_access_rules><topic_rule>
      <topic_expression>*</topic_expression>
      <enable_discovery_protection>true</enable_discovery_protection>
    </topic_rule></topic_access_rules>
  </domain_rule></domain_access_rules>
</dds>
"""


@pytest.fixture
def secured(tmp_path):
    """Security as seen from the enclave /lox, with a changed governance file or environment."""

    def make(old="", new="", **environ):
        for enclave in ("lox", "nav", "arm/left"):
            (tmp_path / "enclaves" / enclave).mkdir(parents=True, exist_ok=True)
            (tmp_path / "enclaves" / enclave / "cert.pem").touch()
        assert old in GOVERNANCE
        (tmp_path / "enclaves/lox/governance.p7s").write_text(GOVERNANCE.replace(old, new) if old else GOVERNANCE)
        return Security(
            {
                "ROS_SECURITY_ENABLE": "true",
                "ROS_SECURITY_STRATEGY": "Enforce",
                "ROS_SECURITY_KEYSTORE": str(tmp_path),
                "ROS_SECURITY_ENCLAVE_OVERRIDE": "/lox",
                **environ,
            }
        )

    return make


def test_the_key_is_in_the_endpoint_id_of_both_vendors():
    fast, cyclone = "ae597208aab1d831964a960200001303", "ae597208aab1ed6462fcde1c00001603"
    assert key_id(fast) == key_id(cyclone) == key_id_of("/nav") == "key:ae597208aab1"
    assert key_id_of("/rogue") == "key:9a3509db63b6" and key_id_of("key:9a3509db63b6") == "key:9a3509db63b6"


def test_what_may_be_approved():
    for good in ("/", "/nav", "/arm/left", "key:ae597208aab1"):
        assert valid(good), good
    for bad in ("", "nav", "/nav/", "//nav", "CN=/nav", "key:0e597208aab1", "key:ae59", "/a b", "/" + "x" * 64):
        assert not valid(bad), bad


def test_names_the_enclave_of_a_key(secured):
    s = secured()
    assert s.state == PROVEN and "is on" in s.words()
    assert s.record("ae597208aab1" + "0" * 20) == {"enclave_or_key": "/nav", "proven": True}
    assert s.name(key_id_of("/arm/left")[4:] + "0" * 20) == "/arm/left"
    assert s.name("9a3509db63b6" + "0" * 20) == "key:9a3509db63b6"
    assert s.know(["/rogue"]).name("9a3509db63b6" + "0" * 20) == "/rogue"
    assert s.record("010f32a71c00" + "0" * 20) == {"enclave_or_key": None, "proven": False}


def test_without_security_an_id_proves_nothing(secured):
    for environ in ({}, {"ROS_SECURITY_ENABLE": "false"}, {"ROS_SECURITY_ENABLE": "TRUE"}):
        s = Security(environ)
        assert s.state == OFF and s.name("ae597208aab1" + "0" * 20) is None and "unauthenticated" in s.words()


@pytest.mark.parametrize(
    "old, new, why",
    [
        ("participants>false", "participants>true", "allow_unauthenticated_participants"),
        ("<allow_unauthenticated_participants>false</allow_unauthenticated_participants>", "", "allow_unauth"),
        ("<domain_rule>", "<x>", "no rules"),
        ("</domain_rule>", "</domain_rule>" + "<domain_rule></domain_rule>", "allow_unauthenticated"),
    ],
)
def test_a_governance_file_that_lets_others_in_proves_nothing(secured, old, new, why):
    s = secured(old, new)
    assert s.state == OPEN and why in s.words()


def test_discovery_must_be_protected_one_way_or_the_other(secured):
    assert secured("SIGN", "NONE").state == PROVEN  # discovery is encrypted
    assert secured("ENCRYPT", "NONE").state == PROVEN  # every message is signed
    both = GOVERNANCE.split("<rtps")[0].split("<discovery")[1]
    assert secured(f"<discovery{both}<rtps_protection_kind>SIGN", "<rtps_protection_kind>NONE").state == OPEN


def test_without_enforce_or_a_readable_file_nothing_is_proven(secured):
    assert "Enforce" in secured(ROS_SECURITY_STRATEGY="Permissive").words()
    s = secured(ROS_SECURITY_ENCLAVE_OVERRIDE="/gone")
    assert s.state == OPEN and "cannot read" in s.words()
