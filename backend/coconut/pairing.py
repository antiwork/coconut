"""The paired devices of a service and their pairing codes, with the standard library only.

The full service (service.py) and the operator command `--pair` (server.py) use these functions. They need only the
database, so a module that must not load the full runtime can use them too.

- `devices`: one row for each paired device, with the hash of its token. `peer_key` is the static Noise key of a phone
  that paired through the tunnel sidecar.
- `pairing`: the hash of each pairing code, its expiry, whether it was used, and `tunnel` for a secret of a version 2
  link, which pairs only through the tunnel.
- `pair_attempts`: the time of each pairing attempt of the last minute, for the rate limit.
"""
from __future__ import annotations

import base64
import secrets
import time

from .service_base import ServiceError, digest, now, uid

SCHEMA = '''
CREATE TABLE IF NOT EXISTS devices (id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pairing (hash TEXT PRIMARY KEY, expires REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pair_attempts (created REAL NOT NULL);
'''
# A version 2 link is valid for ten minutes, because the person may get it from the harness in a chat.
TUNNEL_PAIRING_LIFETIME = 600


def migrate_device_peers(db):
    """Add the tunnel columns to a store from before the relay transport.

    `devices.peer_key` is the static Noise key of a phone that paired through the tunnel sidecar. `pairing.tunnel` marks
    a pairing secret from a version 2 link, which pairs only through the tunnel.
    """
    for table, column, kind in (('devices', 'peer_key', 'TEXT'), ('pairing', 'tunnel', 'INTEGER NOT NULL DEFAULT 0')):
        columns = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
        # A missing table comes later from the full schema, and this runs again then.
        if columns and column not in columns:
            db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {kind}')


def issue_pairing_code(db, lifetime: float, tunnel: bool = False) -> tuple[str, int]:
    """Store the hash of a new pairing code, and return the code and its expiry in Unix seconds.

    A tunnel secret is for a version 2 link: 32 random bytes that pair only through the tunnel sidecar.
    """
    code = tunnel_secret() if tunnel else ''.join(secrets.choice('0123456789') for _ in range(10))
    expires = int(time.time() + lifetime)
    # A used code stays until it expires: `coconut pair` reads its `used` to confirm the pairing (pairingSecretUsed),
    # also while another code is made. `used` already refuses a second use.
    db.execute('DELETE FROM pairing WHERE expires < ?', (time.time(),))
    db.execute('INSERT INTO pairing(hash,expires,tunnel) VALUES (?,?,?)', (digest(code), expires, int(tunnel)))
    return code, expires


def pair_device(db, data: dict, paired, peer: str | None = None) -> dict | ServiceError:
    """Use a pairing code inside the caller's write transaction. Return the device token, or the error to raise.

    Failed attempts commit with the transaction, so retries cannot bypass the rate limit. `paired(device_id)` records the event.
    `peer` is the phone's static key from the tunnel sidecar, or None for a request to the main loopback listener. A tunnel
    secret pairs only through the tunnel, and a 10-digit code only on the main listener, for a tool on this Mac. The
    device keeps the key, and `device_for_token` requires it.
    """
    stamp = time.time()
    db.execute('DELETE FROM pair_attempts WHERE created < ?', (stamp - 60,))
    attempts = db.execute('SELECT COUNT(*) FROM pair_attempts').fetchone()[0]
    db.execute('INSERT INTO pair_attempts(created) VALUES (?)', (stamp,))
    row = db.execute('SELECT expires,used,tunnel FROM pairing WHERE hash=?', (digest(str(data.get('code', ''))),)).fetchone()
    if attempts >= 5:
        return ServiceError(429, 'Too many pairing attempts. Wait one minute.')
    if not row or row[0] < stamp or row[1] or bool(row[2]) != (peer is not None):
        return ServiceError(401, 'The pairing code is invalid or expired.')
    name = str(data.get('device_name', 'iPhone'))[:80]
    device_id, token = uid(), secrets.token_urlsafe(32)
    db.execute('UPDATE pairing SET used=1 WHERE hash=?', (digest(str(data['code'])),))
    db.execute('INSERT INTO devices(id,name,token_hash,created_at,peer_key) VALUES (?,?,?,?,?)',
               (device_id, name, digest(token), now(), peer))
    paired(device_id)
    return {'token': token, 'device_id': device_id}


def tunnel_secret() -> str:
    """The one-time secret of a version 2 pairing link: 32 random bytes in unpadded base64url."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('=')


def device_for_token(db, token: str, peer: str | None = None) -> str:
    """Return the device of a token. A phone that paired through the tunnel must connect with the same static key."""
    row = db.execute('SELECT id,peer_key FROM devices WHERE token_hash=?', (digest(token),)).fetchone()
    if not row or row[1] != peer:
        raise ServiceError(401, 'Pair this phone with the Mac to continue.')
    return row[0]
