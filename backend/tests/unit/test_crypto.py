import pytest

from app.security.crypto import CryptoError, Envelope, decode_master_key, generate_master_key


@pytest.fixture
def env() -> Envelope:
    return Envelope(decode_master_key(generate_master_key()))


def test_roundtrip(env: Envelope) -> None:
    dek = env.new_wrapped_dek()
    blob = env.encrypt(dek, b"cookie-jar", user_id="u1", purpose="session:naukri")
    assert b"cookie-jar" not in blob
    assert env.decrypt(dek, blob, user_id="u1", purpose="session:naukri") == b"cookie-jar"


def test_json_roundtrip(env: Envelope) -> None:
    dek = env.new_wrapped_dek()
    blob = env.encrypt_json(dek, {"cookies": [1, 2]}, user_id="u1", purpose="p")
    assert env.decrypt_json(dek, blob, user_id="u1", purpose="p") == {"cookies": [1, 2]}


@pytest.mark.parametrize(("user_id", "purpose"), [("u2", "p"), ("u1", "other")])
def test_ciphertext_bound_to_user_and_purpose(env: Envelope, user_id: str, purpose: str) -> None:
    dek = env.new_wrapped_dek()
    blob = env.encrypt(dek, b"secret", user_id="u1", purpose="p")
    with pytest.raises(CryptoError):
        env.decrypt(dek, blob, user_id=user_id, purpose=purpose)


def test_tamper_detected(env: Envelope) -> None:
    dek = env.new_wrapped_dek()
    blob = bytearray(env.encrypt(dek, b"secret", user_id="u1", purpose="p"))
    blob[-1] ^= 1
    with pytest.raises(CryptoError):
        env.decrypt(dek, bytes(blob), user_id="u1", purpose="p")


def test_other_users_dek_cannot_decrypt(env: Envelope) -> None:
    dek_a, dek_b = env.new_wrapped_dek(), env.new_wrapped_dek()
    blob = env.encrypt(dek_a, b"secret", user_id="u1", purpose="p")
    with pytest.raises(CryptoError):
        env.decrypt(dek_b, blob, user_id="u1", purpose="p")


def test_wrong_master_key_cannot_unwrap() -> None:
    a = Envelope(decode_master_key(generate_master_key()))
    b = Envelope(decode_master_key(generate_master_key()))
    dek = a.new_wrapped_dek()
    blob = a.encrypt(dek, b"x", user_id="u", purpose="p")
    with pytest.raises(CryptoError):
        b.decrypt(dek, blob, user_id="u", purpose="p")


@pytest.mark.parametrize("raw", ["", "not base64!!", "c2hvcnQ="])
def test_bad_master_key(raw: str) -> None:
    with pytest.raises(CryptoError):
        decode_master_key(raw)
