"""Check the Plasma Login Manager fingerprint fallback."""
import ctypes
import ctypes.util
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
COMPONENT = REPO / 'system/plasmalogin-fingerprint'
HELPER = COMPONENT / 'password-empty'

spec = importlib.util.spec_from_file_location('plm_fingerprint', COMPONENT / 'apply.py')
plm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plm)

# /usr/lib/pam.d/plasmalogin from plasma-login-manager 6.8.3 (Fedora 45).
STOCK = """auth     [success=done ignore=ignore default=bad] pam_selinux_permit.so
auth        substack      password-auth
-auth        optional      pam_gnome_keyring.so
-auth        optional      pam_kwallet5.so
-auth        optional      pam_kwallet.so
-auth        optional      pam_oo7.so
auth        include       postlogin

account     required      pam_nologin.so
account     include       password-auth
"""


class ApplyTest(unittest.TestCase):
    def test_inserts_fingerprint_path_before_password_auth(self):
        lines = plm.apply(STOCK).splitlines()
        exec_line = next(i for i, line in enumerate(lines) if 'pam_exec.so' in line)
        self.assertIn('[success=ok default=1]', lines[exec_line])
        self.assertIn('expose_authtok /usr/libexec/james-os-pam-password-empty', lines[exec_line])
        # default=1 must skip exactly the pam_fprintd line.
        self.assertIn('pam_fprintd.so', lines[exec_line + 1])
        self.assertIn('[success=done default=die]', lines[exec_line + 1])
        self.assertRegex(lines[exec_line + 2], r'^auth\s+substack\s+password-auth$')
        self.assertIn('pam_selinux_permit.so', lines[0])
        self.assertEqual(plm.apply(STOCK).replace(plm.LINES, ''), STOCK)

    def test_refuses_to_patch_twice(self):
        with self.assertRaises(SystemExit):
            plm.apply(plm.apply(STOCK))

    def test_refuses_unexpected_layout(self):
        with self.assertRaises(SystemExit):
            plm.apply(STOCK.replace('auth        substack      password-auth\n', ''))
        with self.assertRaises(SystemExit):
            plm.apply('auth sufficient pam_fprintd.so\n' + STOCK)


class HelperTest(unittest.TestCase):
    def run_helper(self, data):
        return subprocess.run(['/bin/sh', str(HELPER)], input=data, check=False).returncode

    def test_empty_password_succeeds(self):
        self.assertEqual(self.run_helper(b'\0'), 0)
        self.assertEqual(self.run_helper(b''), 0)

    def test_typed_password_fails(self):
        self.assertNotEqual(self.run_helper(b'hunter2\0'), 0)
        self.assertNotEqual(self.run_helper(b' \0'), 0)
        # Command substitution strips newlines; they must still count as typed.
        self.assertNotEqual(self.run_helper(b'\nsecret\0'), 0)
        self.assertNotEqual(self.run_helper(b'\n\0'), 0)
        self.assertNotEqual(self.run_helper(b'\tsecret\0'), 0)
        self.assertNotEqual(self.run_helper(b'\xff\0'), 0)


def find_module(name):
    for directory in ('/usr/lib64/security', '/usr/lib/security', '/usr/lib/x86_64-linux-gnu/security'):
        if os.path.exists(os.path.join(directory, name)):
            return True
    return False


LIBPAM = ctypes.util.find_library('pam')


@unittest.skipUnless(LIBPAM and find_module('pam_exec.so') and find_module('pam_fprintd.so'),
                     'needs libpam with pam_exec and pam_fprintd')
class PamStackTest(unittest.TestCase):
    """Drive the patched stack through libpam with a scripted conversation.

    password-auth is replaced by pam_deny, so no real password is checked.
    """

    def authenticate(self, password):
        pam = ctypes.CDLL(LIBPAM)
        if not hasattr(pam, 'pam_start_confdir'):
            self.skipTest('libpam lacks pam_start_confdir')
        libc = ctypes.CDLL(None)
        libc.calloc.restype = ctypes.c_void_p
        libc.strdup.restype = ctypes.c_void_p

        class Msg(ctypes.Structure):
            _fields_ = [('style', ctypes.c_int), ('msg', ctypes.c_char_p)]

        class Resp(ctypes.Structure):
            _fields_ = [('resp', ctypes.c_void_p), ('retcode', ctypes.c_int)]

        conv_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Msg)),
                                     ctypes.POINTER(ctypes.POINTER(Resp)), ctypes.c_void_p)

        class Conv(ctypes.Structure):
            _fields_ = [('conv', conv_type), ('appdata', ctypes.c_void_p)]

        prompts = []

        def conv(count, messages, responses, _):
            array = ctypes.cast(libc.calloc(count, ctypes.sizeof(Resp)), ctypes.POINTER(Resp))
            for i in range(count):
                message = messages[i].contents
                prompts.append(message.style)
                if message.style in (1, 2):
                    array[i].resp = libc.strdup(password.encode())
            responses[0] = array
            return 0

        with tempfile.TemporaryDirectory() as confdir:
            helper = Path(confdir) / 'password-empty'
            helper.write_text(HELPER.read_text())
            helper.chmod(0o755)
            Path(confdir, 'password-auth').write_text('auth required pam_deny.so\n')
            # Keep the auth lines this change adds and the password-auth
            # substack; SELinux, keyring and postlogin lines need a real login.
            stack = [line for line in plm.apply(STOCK, helper=str(helper)).splitlines()
                     if line.startswith('auth') and 'pam_selinux_permit' not in line
                     and 'postlogin' not in line]
            Path(confdir, 'plasmalogin').write_text('\n'.join(stack) + '\n')
            callback = conv_type(conv)
            handle = ctypes.c_void_p()
            pam.pam_start_confdir.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(Conv),
                                              ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
            conversation = Conv(callback, None)
            self.assertEqual(pam.pam_start_confdir(b'plasmalogin', b'nobody', ctypes.byref(conversation),
                                                   confdir.encode(), ctypes.byref(handle)), 0)
            started = time.monotonic()
            result = pam.pam_authenticate(handle, 0)
            pam.pam_end(handle, result)
            return result, prompts, time.monotonic() - started

    def test_typed_password_skips_fingerprint_and_prompts_once(self):
        result, prompts, _ = self.authenticate('typed')
        self.assertEqual(result, 7)  # PAM_AUTH_ERR from the pam_deny password-auth stand-in
        self.assertEqual(prompts.count(1), 1)

    def test_empty_password_reaches_fingerprint(self):
        result, prompts, _ = self.authenticate('')
        # pam_fprintd, not the password stack, decides: nobody has no prints.
        self.assertNotEqual(result, 0)
        self.assertNotEqual(result, 7)


if __name__ == '__main__':
    unittest.main()
