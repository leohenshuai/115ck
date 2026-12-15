"""Native safety source guards plus a migration decision model.
These tests DO NOT execute Objective-C or Security.framework. Real-device
Keychain fault injection and launch tests remain required before release.
Run: python3 tests/native_safety_test.py
"""
import errno
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from test_storage_safety import load_backend

SOURCE = (Path(__file__).resolve().parents[2] / 'Sources/main.m').read_text()
METHOD = SOURCE.split('+ (NSData *)vaultKeyStore:(NSString **)store allowCreate:(BOOL)allowCreate {', 1)[1].split('\n- (void)userContentController:', 1)[0]


def model(read_status, existing=None, legacy=None, add_status='success', readback=None, allow_create=False):
    """Specification model, not a substitute for running the native code."""
    if read_status not in ('success', 'not_found'):
        return None, legacy
    if read_status == 'success' and (existing is None or len(existing) != 32):
        return None, legacy
    if legacy is not None and len(legacy) != 32:
        return None, legacy
    if existing is not None and legacy is not None and existing != legacy:
        return None, legacy
    candidate = existing if existing is not None else legacy
    if candidate is None:
        if not allow_create:
            return None, legacy
        candidate = b'N' * 32
    if existing is None and add_status not in ('success', 'duplicate'):
        return None, legacy
    if readback != candidate:
        return None, legacy
    return readback, None


class NativeSourceGuards(unittest.TestCase):
    def test_fixed_origin(self):
        self.assertIn('static const int kPort = 8090;', SOURCE)
        self.assertNotIn('CKPortFromFile(', SOURCE)
        self.assertNotIn('gBackendPort', SOURCE)
        self.assertIn('o.port == kPort', SOURCE)

    def test_bridge_checks_are_retained(self):
        self.assertEqual(SOURCE.count('if (!CKTrustedMessage(m))'), 4)
        self.assertIn('BOOL proof = CKProofOK(r, pn);', SOURCE)
        self.assertIn('if (CKProofOK(hr, self.nonce))', SOURCE)

    def test_retry_wakes_backend_and_probes_again(self):
        retry = SOURCE.split("- (void)doRetry {", 1)[1].split("\n}", 1)[0]
        self.assertLess(retry.index("CKRequestBackendRetry();"), retry.index("[self startProbe];"))
        self.assertIn("O_NONBLOCK", SOURCE)
        self.assertIn('setenv("CK115_RETRY_FD", descriptor, 1)', SOURCE)

    def test_legacy_before_random(self):
        self.assertLess(METHOD.index('NSData *legacy ='), METHOD.index('SecRandomCopyBytes'))
        self.assertIn('st != errSecSuccess && st != errSecItemNotFound', METHOD)
        self.assertLess(METHOD.index('if (!allowCreate)'), METHOD.index('SecRandomCopyBytes'))
        self.assertIn('if ((!hasLegacy && !legacyAbsent)', METHOD)
        self.assertIn('BOOL allowCreate = [body[@"allowCreate"] isEqual:@YES];', SOURCE)

    def test_readback_before_removal(self):
        self.assertLess(METHOD.index('NSData *verified = readKey'), METHOD.index('removeItemAtPath:fp'))
        self.assertLess(METHOD.index('![verified isEqualToData:candidate]'), METHOD.index('removeItemAtPath:fp'))
        self.assertIn('@synchronized(self)', METHOD)
        self.assertNotIn('writeToFile:', METHOD)

    def test_conflicting_keys_preserved(self):
        self.assertIn('existing && legacy && ![existing isEqualToData:legacy]', METHOD)
        self.assertIn('return verified;', METHOD)


class EmbeddedPortRetry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend = load_backend()

    def test_waits_for_retry_and_binds_only_fixed_port(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        waits = []

        def wait(timeout):
            waits.append(timeout)
            if timeout is None:
                os.write(write_fd, b"r")
                return [object()]
            return []

        selector = MagicMock()
        selector.__enter__.return_value.select.side_effect = wait
        busy = OSError(errno.EADDRINUSE, "fixture: port busy")
        server = object()
        with patch.object(self.backend, "PORT", 8090), \
                patch.object(self.backend.selectors, "DefaultSelector", return_value=selector), \
                patch.object(self.backend, "LocalHTTPServer",
                             side_effect=[busy] * 5 + [server]) as bind, \
                patch("builtins.print"):
            self.assertIs(self.backend._bind_embedded_with_retry(read_fd), server)
        self.assertEqual(waits, [0.5, 0.5, 0.5, 0.5, None])
        self.assertEqual([call.args[0] for call in bind.call_args_list], [("127.0.0.1", 8090)] * 6)

    def test_errors_other_than_port_conflict_fail_immediately(self):
        selector = MagicMock()
        with patch.object(self.backend.selectors, "DefaultSelector", return_value=selector), \
                patch.object(self.backend, "LocalHTTPServer",
                             side_effect=OSError(errno.EACCES, "fixture: bind denied")):
            with self.assertRaises(OSError) as caught:
                self.backend._bind_embedded_with_retry(12)
        self.assertEqual(caught.exception.errno, errno.EACCES)
        selector.__enter__.return_value.select.assert_not_called()


class MigrationDecisionModel(unittest.TestCase):
    def test_cases(self):
        old, other = b'L' * 32, b'O' * 32
        cases = [
            ('legacy migrates', 'not_found', None, old, 'success', old, (old, None)),
            ('duplicate same', 'not_found', None, old, 'duplicate', old, (old, None)),
            ('duplicate differs', 'not_found', None, old, 'duplicate', other, (None, old)),
            ('add unavailable', 'not_found', None, old, 'denied', None, (None, old)),
            ('read unavailable', 'locked', None, old, 'success', old, (None, old)),
            ('readback unavailable', 'not_found', None, old, 'success', None, (None, old)),
            ('existing differs', 'success', other, old, 'success', other, (None, old)),
            ('existing same', 'success', old, old, 'success', old, (old, None)),
            ('existing only', 'success', old, None, 'success', old, (old, None)),
            ('fresh install', 'not_found', None, None, 'success', b'N' * 32, (b'N' * 32, None)),
            ('existing ciphertext, key absent', 'not_found', None, None, 'success', b'N' * 32, (None, None)),
            ('invalid legacy', 'not_found', None, b'bad', 'success', None, (None, b'bad')),
        ]
        for name, status, existing, legacy, added, back, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(model(status, existing, legacy, added, back, allow_create=name == "fresh install"), expected)


if __name__ == '__main__':
    unittest.main()
