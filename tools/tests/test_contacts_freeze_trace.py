# SPDX-License-Identifier: Apache-2.0
"""Host checks for the Contacts freeze trace.

The trace records reported sender, target, cached connection and
thaw reason for ContactsProvider2. It does not thaw that process. Run from
anywhere:

    python3 tools/tests/test_contacts_freeze_trace.py
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PATCH_DIR = ROOT / 'patches/lineage-24.0/frameworks_base'
TRACE_PATH = 'core/java/com/android/internal/os/ContactsProviderFreezeTrace.java'
TOUCHED = {
    'core/java/android/app/ActivityThread.java',
    TRACE_PATH,
    'services/core/java/com/android/server/am/CachedAppOptimizer.java',
    'services/core/java/com/android/server/am/ContentProviderHelper.java',
}


def javac_binary():
    found = shutil.which('javac')
    if found:
        return found
    home = os.environ.get('JAVA_HOME')
    if home and (Path(home) / 'bin/javac').is_file():
        return str(Path(home) / 'bin/javac')
    candidates = sorted(path for path in Path.home().glob('.local/jdk/*/bin/javac') if path.is_file())
    if candidates:
        return str(candidates[-1])
    raise AssertionError('javac not found on PATH, JAVA_HOME, or ~/.local/jdk')


def contacts_patch():
    found = sorted(PATCH_DIR.glob('*contacts*.patch'))
    if len(found) != 1:
        raise AssertionError(f'expected one *contacts*.patch, found {found}')
    return found[0]


def added_lines(patch_text):
    lines = []
    for line in patch_text.splitlines():
        if line.startswith('+++') or line.startswith('---'):
            continue
        if line.startswith('+'):
            lines.append(line[1:])
    return '\n'.join(lines)


def extract_new_file(patch_text, path):
    marker = f'+++ b/{path}\n'
    start = patch_text.index(marker) + len(marker)
    body = []
    for line in patch_text[start:].splitlines():
        if line.startswith('diff --git '):
            break
        if line.startswith('@@'):
            continue
        if line.startswith('+'):
            body.append(line[1:])
        elif line.startswith('\\'):
            continue
        else:
            raise AssertionError(f'unexpected new-file line: {line!r}')
    return '\n'.join(body) + '\n'


class ContactsFreezeTraceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch_text = contacts_patch().read_text()
        cls.added = added_lines(cls.patch_text)

    def test_patch_is_scoped_to_contacts_trace(self):
        paths = set()
        for line in self.patch_text.splitlines():
            if line.startswith('diff --git '):
                paths.add(line.split()[3][2:])
        self.assertEqual(paths, TOUCHED)
        self.assertNotIn('unfreezeTemporarily', self.added)
        self.assertIn('SUBREASON_FREEZER_BINDER_TRANSACTION, fromPid)', self.added)
        self.assertIn('pid, 0, "sync detected at thaw"', self.added)
        self.assertNotIn('mLastBinderError', self.added)
        self.assertEqual(self.added.count('Log.isLoggable("ScoutContacts", Log.DEBUG)'), 3)
        helper = self.patch_text.split(
            'diff --git a/services/core/java/com/android/server/am/ContentProviderHelper.java'
        )[1]
        self.assertLess(
            helper.index('holdsProviderConnection(r, cpr)'),
            helper.index('getContentProviderImpl: incProviderCountLocked'))
        dialer = self.patch_text.split('diff --git a/core/java/android/app/ActivityThread.java')[1]
        dialer = dialer.split('diff --git ')[0]
        self.assertLess(dialer.index('isContactsAuthority'), dialer.index('isDialerProcess'))
        self.assertLess(dialer.index('isDialerProcess'), dialer.index('shouldLogClientCacheHit'))

    def test_trace_decisions(self):
        source = extract_new_file(self.patch_text, TRACE_PATH)
        self.assertIn('package com.android.internal.os;', source)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            java = root / TRACE_PATH
            java.parent.mkdir(parents=True)
            java.write_text(source)
            driver = root / 'ContactsFreezeTraceTest.java'
            driver.write_text(DRIVER)
            subprocess.run(
                [javac_binary(), '--release', '17', '-d', tmp, str(java), str(driver)],
                check=True, cwd=tmp)
            run = subprocess.run(
                ['java', '-cp', tmp, 'ContactsFreezeTraceTest'],
                check=True, cwd=tmp, capture_output=True, text=True)
        self.assertEqual(run.stdout.strip(), 'PASS')
        self.assertEqual(run.stderr, '')


DRIVER = r'''
import com.android.internal.os.ContactsProviderFreezeTrace;

public class ContactsFreezeTraceTest {
    static void check(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        final String contacts = ContactsProviderFreezeTrace.PROVIDER_CLASS;
        check(ContactsProviderFreezeTrace.isContactsProviderClass(contacts), "class");
        check(!ContactsProviderFreezeTrace.isContactsProviderClass(
                "com.motorola.camera5.provider.photos.specialtype"), "other class");
        check(ContactsProviderFreezeTrace.isContactsAuthority("com.android.contacts"), "auth");
        check(ContactsProviderFreezeTrace.isContactsAuthority("contacts"), "legacy auth");
        check(!ContactsProviderFreezeTrace.isContactsAuthority("call_log"), "call log");
        check(!ContactsProviderFreezeTrace.isContactsAuthority(null), "null auth");
        check(ContactsProviderFreezeTrace.isDialerProcess("com.android.dialer"), "dialer");
        check(ContactsProviderFreezeTrace.isDialerProcess("com.android.incallui"), "incall");
        check(!ContactsProviderFreezeTrace.isDialerProcess("com.google.android.apps.photos"),
                "photos");
        check(!ContactsProviderFreezeTrace.isDialerProcess(null), "null process");

        check(!ContactsProviderFreezeTrace.shouldTraceFrozenAcquisition(true, false, false),
                "awake contacts");
        check(ContactsProviderFreezeTrace.shouldTraceFrozenAcquisition(true, true, false),
                "frozen");
        check(ContactsProviderFreezeTrace.shouldTraceFrozenAcquisition(true, false, true),
                "pending");
        check(!ContactsProviderFreezeTrace.shouldTraceFrozenAcquisition(false, true, true),
                "other provider");

        String acquire = ContactsProviderFreezeTrace.acquisitionMessage(
                2816, 10085, "com.android.dialer", "com.android.dialer",
                2763, "android.process.acore", true, false, false, false, true, true);
        check(acquire.contains("caller=2816/10085"), acquire);
        check(acquire.contains("pkg=com.android.dialer"), acquire);
        check(acquire.contains("host=2763/android.process.acore"), acquire);
        check(acquire.contains("frozen=true->false"), acquire);
        check(acquire.contains("cached=true"), acquire);
        check(acquire.contains("stable=true"), acquire);
        check(!acquire.contains("thaw=true"), acquire);
        check(ContactsProviderFreezeTrace.acquisitionMessage(
                1, 2, null, null, 3, null, true, false, true, false, false, false)
                .contains("pkg=?"), "null package");

        String thaw = ContactsProviderFreezeTrace.thawMessage(
                2763, "android.process.acore", 7, true);
        check(thaw.contains("pid=2763"), thaw);
        check(thaw.contains("reason=7"), thaw);
        check(thaw.contains("wasFrozen=true"), thaw);

        String monitor = ContactsProviderFreezeTrace.killMessage(2763, 2816, "frozen reply");
        check(monitor.contains("target=2763 caller=2816"), monitor);
        String thawKill = ContactsProviderFreezeTrace.killMessage(2763, 0, "sync detected at thaw");
        check(thawKill.contains("target=2763 caller=unknown"), thawKill);
        check(ContactsProviderFreezeTrace.shouldLogClientCacheHit(10_000), "first cache");
        check(!ContactsProviderFreezeTrace.shouldLogClientCacheHit(19_999), "inside window");
        check(ContactsProviderFreezeTrace.shouldLogClientCacheHit(20_000), "next window");
        String cache = ContactsProviderFreezeTrace.clientCacheMessage(
                "com.android.dialer", "com.android.contacts", true);
        check(cache.contains("proc=com.android.dialer"), cache);
        check(cache.contains("auth=com.android.contacts"), cache);
        check(cache.contains("stable=true"), cache);

        System.out.println("PASS");
    }
}
'''


if __name__ == '__main__':
    unittest.main()
