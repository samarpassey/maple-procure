"""The confirmation handle in isolation: four properties, one test each and then some.

`tests/test_export.py` proves the gate holds through the tool. This proves the primitive
underneath it behaves, including the cases the tool cannot easily reach — a handle sealed under
a different key, a rotated key ring, expiry to the second.
"""

from __future__ import annotations

import pytest

from maple_procure.confirm import ConfirmationError, ConfirmationStore, load_keys

KEY = b"k" * 32
OTHER_KEY = b"other-key-that-is-long-enough!!!"
HASH = "a" * 64


def store(**kwargs) -> ConfirmationStore:
    return ConfirmationStore(keys=[KEY], **kwargs)


# --- unforgeable ---------------------------------------------------------------------------


def test_a_handle_does_not_reveal_what_it_authorises():
    # Sealed, not merely signed: a client must not be able to read the payload hash or subject.
    handle = store().mint(payload_hash=HASH, subject="writer")
    assert HASH not in handle
    assert "writer" not in handle


def test_a_handle_from_another_key_is_rejected():
    minted = ConfirmationStore(keys=[KEY]).mint(payload_hash=HASH, subject="writer")
    with pytest.raises(ConfirmationError):
        ConfirmationStore(keys=[OTHER_KEY]).redeem(minted, payload_hash=HASH, subject="writer")


def test_a_tampered_handle_is_rejected():
    handle = store().mint(payload_hash=HASH, subject="writer")
    mangled = handle[:-4] + ("aaaa" if not handle.endswith("aaaa") else "bbbb")
    with pytest.raises(ConfirmationError):
        store().redeem(mangled, payload_hash=HASH, subject="writer")


@pytest.mark.parametrize("token", ["", "nonsense", "v1.", "v1.!!!!"])
def test_junk_is_rejected_rather_than_crashing(token):
    with pytest.raises(ConfirmationError):
        store().redeem(token, payload_hash=HASH, subject="writer")


def test_a_rotated_key_ring_still_honours_an_old_handle():
    # keys[0] seals, every key unseals — the SDK's rotation contract, relied on here.
    old = ConfirmationStore(keys=[OTHER_KEY]).mint(payload_hash=HASH, subject="writer")
    rotated = ConfirmationStore(keys=[KEY, OTHER_KEY])
    assert rotated.redeem(old, payload_hash=HASH, subject="writer").subject == "writer"


# --- expiring ------------------------------------------------------------------------------


def test_a_fresh_handle_is_accepted():
    subject = store()
    handle = subject.mint(payload_hash=HASH, subject="writer")
    redeemed = subject.redeem(handle, payload_hash=HASH, subject="writer")
    assert redeemed.payload_hash == HASH and redeemed.subject == "writer"


def test_expiry_is_checked_to_the_second():
    now = [1000.0]
    subject = ConfirmationStore(keys=[KEY], ttl=300.0, clock=lambda: now[0])
    handle = subject.mint(payload_hash=HASH, subject="writer")
    now[0] += 299.9
    subject.redeem(handle, payload_hash=HASH, subject="writer")  # still good

    again = ConfirmationStore(keys=[KEY], ttl=300.0, clock=lambda: now[0])
    handle2 = again.mint(payload_hash=HASH, subject="writer")
    now[0] += 300.0
    with pytest.raises(ConfirmationError, match="expired"):
        again.redeem(handle2, payload_hash=HASH, subject="writer")


def test_spent_nonces_are_forgotten_once_they_could_not_be_replayed_anyway():
    # White-box on purpose: pruning has no external effect, so the only way to catch an
    # unbounded set growing for the life of the process is to look at it.
    now = [1000.0]
    subject = ConfirmationStore(keys=[KEY], ttl=10.0, clock=lambda: now[0])
    subject.redeem(subject.mint(payload_hash=HASH, subject="w"), payload_hash=HASH, subject="w")
    assert len(subject._spent) == 1

    now[0] += 11.0  # the first nonce is now past its expiry and unreplayable regardless
    subject.redeem(subject.mint(payload_hash=HASH, subject="w"), payload_hash=HASH, subject="w")
    assert len(subject._spent) == 1, "the expired nonce should have been dropped, not kept"


# --- payload-bound -------------------------------------------------------------------------


def test_a_handle_for_other_content_is_rejected():
    handle = store().mint(payload_hash=HASH, subject="writer")
    with pytest.raises(ConfirmationError, match="changed"):
        store().redeem(handle, payload_hash="b" * 64, subject="writer")


def test_a_handle_for_another_caller_is_rejected():
    handle = store().mint(payload_hash=HASH, subject="writer")
    with pytest.raises(ConfirmationError, match="different caller"):
        store().redeem(handle, payload_hash=HASH, subject="someone-else")


# --- single-use ----------------------------------------------------------------------------


def test_a_handle_works_once():
    subject = store()
    handle = subject.mint(payload_hash=HASH, subject="writer")
    subject.redeem(handle, payload_hash=HASH, subject="writer")
    with pytest.raises(ConfirmationError, match="already been used"):
        subject.redeem(handle, payload_hash=HASH, subject="writer")


def test_two_handles_for_the_same_content_are_distinct():
    # Otherwise redeeming one would spend the other, and a second preview would be useless.
    subject = store()
    first = subject.mint(payload_hash=HASH, subject="writer")
    second = subject.mint(payload_hash=HASH, subject="writer")
    assert first != second
    subject.redeem(first, payload_hash=HASH, subject="writer")
    subject.redeem(second, payload_hash=HASH, subject="writer")


def test_single_use_does_not_survive_a_restart():
    # Honest about the limit: the spent set is per process, so a handle minted before a restart
    # is unredeemable (unknown key) but one minted under a shared key could be replayed by a
    # second instance. KNOWN_LIMITATIONS.md says so.
    handle = ConfirmationStore(keys=[KEY]).mint(payload_hash=HASH, subject="writer")
    fresh = ConfirmationStore(keys=[KEY])
    fresh.redeem(handle, payload_hash=HASH, subject="writer")  # a different process would allow it


# --- configuration ---------------------------------------------------------------------------


def test_keys_come_from_the_environment():
    keys = load_keys({"MAPLE_PROCURE_CONFIRM_KEYS": "a" * 32 + " " + "b" * 32})
    assert len(keys) == 2


def test_an_absent_key_yields_a_process_local_one():
    assert len(load_keys({})[0]) == 32


def test_a_short_key_is_refused_at_construction():
    # Fails at startup rather than quietly weakening every handle.
    with pytest.raises(ValueError, match="32 bytes"):
        ConfirmationStore(keys=[b"too-short"])
