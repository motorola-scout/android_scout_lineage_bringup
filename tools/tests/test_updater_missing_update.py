# SPDX-License-Identifier: Apache-2.0
"""Apply the Updater missing-download patch to pinned LineageOS 24 source and
exercise stale status against the real receiver, controller and restore rules.
"""
from pathlib import Path
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

PIN = '1623c335bdc527d13f44b1a3cfff3a366e45f904'
REMOTE = 'https://github.com/LineageOS/android_packages_apps_Updater.git'
PATCH = (Path(__file__).resolve().parents[2] / 'patches/lineage-24.0'
         / 'packages_apps_Updater'
         / '0001-Updater-ignore-a-status-broadcast-when-the-download-is-gone.patch')
SERVICE = Path('app/src/main/java/org/lineageos/updater/controller/UpdaterService.java')
CONTROLLER = Path('app/src/main/java/org/lineageos/updater/controller/UpdaterController.java')
STATUS = Path('app/src/main/java/org/lineageos/updater/data/UpdateStatus.kt')
ENTITY = Path('app/src/main/java/org/lineageos/updater/data/source/local/UpdateEntity.kt')

HAS_VERIFIED = '''    fun hasVerifiedPackage(): Boolean = when (this) {
        VERIFIED,
        INSTALLATION_FAILED,
        INSTALLATION_CANCELLED -> true

        else -> false
    }'''
FROM_PERSISTENT = '''        fun fromPersistentStatus(status: Int) = when (status) {
            1 -> PAUSED
            2 -> VERIFIED
            else -> UNKNOWN
        }'''


def javac():
    found = shutil.which('javac')
    if found:
        return found
    candidates = []
    home = os.environ.get('JAVA_HOME')
    if home:
        candidates.append(Path(home) / 'bin/javac')
    candidates.extend(Path('/usr/lib/jvm').glob('*/bin/javac'))
    candidates.extend(Path.home().glob('.local/jdk/*/bin/javac'))
    for path in candidates:
        if path.is_file():
            return str(path)
    raise AssertionError('javac is required to compile the Updater receiver')


def between(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, text=True,
                          capture_output=True)


class UpdaterMissingUpdateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name) / 'Updater'
        subprocess.run(
            ['git', 'clone', '--depth', '1', os.getenv('SCOUT_UPDATER_SOURCE', REMOTE), str(cls.root)],
            check=True, capture_output=True, text=True)
        head = git(cls.root, 'rev-parse', 'HEAD').stdout.strip()
        if head != PIN:
            git(cls.root, 'fetch', '--depth', '1', 'origin', PIN)
            git(cls.root, 'checkout', '--detach', 'FETCH_HEAD')
        cls.upstream = git(cls.root, 'rev-parse', 'HEAD').stdout.strip()
        git(cls.root, 'apply', '--check', str(PATCH))
        git(cls.root, 'apply', str(PATCH))
        git(cls.root, 'diff', '--check')
        cls.service = (cls.root / SERVICE).read_text()
        cls.controller = (cls.root / CONTROLLER).read_text()
        cls.status = (cls.root / STATUS).read_text()
        cls.entity = (cls.root / ENTITY).read_text()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_pinned_upstream_and_patch(self):
        self.assertEqual(self.upstream, PIN)
        self.assertIn(HAS_VERIFIED, self.status)
        self.assertIn(FROM_PERSISTENT, self.status)
        self.assertIn('status = UpdateStatus.fromPersistentStatus(status)', self.entity)
        for column in ('progress', 'eta', 'speed'):
            self.assertNotIn(f'val {column}', self.entity)
        receiver = between(self.service, 'private void onUpdateBroadcast',
                           'private void dismissNotification')
        self.assertLess(receiver.index('if (update == null)'),
                        receiver.index('setNotificationTitle(update)'))
        self.assertIn('update.getTimestamp()', between(
            self.service, 'private void setNotificationTitle', 'private PendingIntent'))
        digest = hashlib.sha256(PATCH.read_bytes()).hexdigest()
        print(f'upstream {self.upstream}')
        print(f'patch {PATCH}')
        print(f'patch-sha256 {digest}')

    def test_stale_status_and_valid_paths(self):
        java = harness(self.service, self.controller, self.status)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'UpdaterHarness.java'
            path.write_text(java)
            compiler = javac()
            compiled = subprocess.run([compiler, str(path)], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            java = str(Path(compiler).with_name('java'))
            run = subprocess.run([java, '-cp', work, 'UpdaterService'],
                                 capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('RESULT ok', run.stdout)
        passed = [line for line in run.stdout.splitlines() if line.startswith('PASS ')]
        self.assertEqual(passed, [
            'PASS stale-status',
            'PASS stale-deletion',
            'PASS stale-progress',
            'PASS stale-install',
            'PASS missing-download-id',
            'PASS local-removal',
            'PASS unpatched-crash',
            'PASS valid-download-progress',
            'PASS valid-install-progress',
            'PASS cancel-online',
            'PASS late-progress-after-cancel',
            'PASS cancel-offline',
            'PASS refresh-keeps-download',
            'PASS refresh-drops-other',
            'PASS refresh-drops-expired',
            'PASS restart-before-load',
            'PASS reboot-paused-progress',
            'PASS reboot-partial-bytes',
            'PASS reboot-missing-offline',
            'PASS reboot-missing-online',
            'PASS reboot-verified',
        ])
        print('\n'.join(passed))


def enum_java(status_kt):
    body = between(status_kt, 'enum class UpdateStatus', 'val isInProgress')
    pairs = re.findall(r'\b([A-Z][A-Z0-9_]*)\((\d+)\)', body)
    if not {'DELETED', 'PAUSED', 'DOWNLOADING', 'VERIFIED', 'UNKNOWN', 'UPDATE_AVAILABLE'} <= {
            name for name, _ in pairs}:
        raise AssertionError(f'unexpected UpdateStatus constants: {pairs}')
    constants = ',\n'.join(f'    {name}({value})' for name, value in pairs)
    return f'''
enum UpdateStatus {{
{constants};
    final int persistentStatus;
    UpdateStatus(int persistentStatus) {{ this.persistentStatus = persistentStatus; }}
    int getPersistentStatus() {{ return persistentStatus; }}
    boolean hasVerifiedPackage() {{
        return this == VERIFIED || this == INSTALLATION_FAILED
                || this == INSTALLATION_CANCELLED;
    }}
    static UpdateStatus fromPersistentStatus(int status) {{
        if (status == 1) return PAUSED;
        if (status == 2) return VERIFIED;
        return UNKNOWN;
    }}
}}
'''


def harness(service, controller, status_kt):
    actions = between(controller, 'public static final String ACTION_DOWNLOAD_PROGRESS',
                      'private final String TAG')
    methods = between(service, '    private void onUpdateBroadcast',
                      '    private PendingIntent getResumePendingIntent')
    normalize = between(controller, '        if (updateInfo.getStatus().hasVerifiedPackage())',
                        '        mDownloads.put(updateInfo.getDownloadId(), new DownloadEntry(builder.build()));')
    pieces = [
        between(controller, '    public Update getUpdate(String downloadId)',
                '    public void setUpdate'),
        between(controller, '    public boolean isDownloading(String downloadId)',
                '    public boolean hasActiveDownloads'),
        between(controller, '    private void removeDownloadClient(DownloadEntry entry)',
                '    private DownloadClient.DownloadCallback getDownloadCallback'),
        between(controller, '    public void setUpdatesAvailableOnline',
                '    public boolean addUpdate(Update update)'),
        between(controller, '    public void cancelDownload(String downloadId)',
                '    public List<Update> getUpdates'),
    ]
    return textwrap.dedent(f'''\
        import java.util.ArrayList;
        import java.util.List;
        import java.util.concurrent.ConcurrentHashMap;

        {STUBS}
        {enum_java(status_kt)}
        {MODEL}
        final class UpdaterService extends Service {{
            static final String TAG = "UpdaterService";
            static final int NOTIFICATION_ID = 10;
            final UpdaterController mUpdaterController;
            final Builder mNotificationBuilder = new Builder();
            final NotificationManager mNotificationManager = new NotificationManager();
            final BigTextStyle mNotificationStyle = new BigTextStyle();
            int stopped;

            UpdaterService(UpdaterController controller) {{
                mUpdaterController = controller;
                controller.service = this;
            }}

            void tryStopSelf() {{ stopped++; }}
            PendingIntent getResumePendingIntent(String downloadId) {{ return null; }}
            PendingIntent getPausePendingIntent(String downloadId) {{ return null; }}
            PendingIntent getCancelPendingIntent(String downloadId) {{ return null; }}
            PendingIntent getRebootPendingIntent() {{ return null; }}
            String getString(int id) {{ return "id" + id; }}
            String getString(int id, Object... args) {{
                StringBuilder out = new StringBuilder();
                for (Object arg : args) {{
                    if (out.length() > 0) out.append(' ');
                    out.append(arg);
                }}
                return out.toString();
            }}
            String trackedId() {{
                if (mNotificationBuilder.extras == null) return null;
                return mNotificationBuilder.extras.getString(UpdaterController.EXTRA_DOWNLOAD_ID);
            }}
            void deliver(String action, String downloadId) {{
                onUpdateBroadcast(action, downloadId);
            }}

        {methods}
            public static void main(String[] args) {{
{MAIN}
        }}

        final class UpdaterController {{
        {actions}
            final String TAG = "UpdaterController";
            final ConcurrentHashMap<String, DownloadEntry> mDownloads = new ConcurrentHashMap<>();
            int mActiveDownloads;
            UpdaterService service;
            Update normalized;

            static final class DownloadClient {{ void cancel() {{}} }}
            static final class DownloadEntry {{
                Update mUpdate;
                DownloadClient mDownloadClient;
                DownloadEntry(Update update) {{ mUpdate = update; }}
            }}

            void notifyUpdateChange(String downloadId) {{
                service.deliver(ACTION_UPDATE_STATUS, downloadId);
            }}
            void notifyUpdateDelete(String downloadId) {{
                service.deliver(ACTION_UPDATE_REMOVED, downloadId);
            }}
            void deleteUpdateAsync(Update update) {{}}
            void tryReleaseWakelock() {{}}
            boolean normalizeUpdate(Update updateInfo, boolean availableOnline) {{
                normalized = null;
                Update.Builder builder = updateInfo.toBuilder();
        {normalize}
                normalized = builder.build();
                return true;
            }}
        {''.join(pieces)}
        }}
        ''')


STUBS = r'''
final class Log {
    static void w(String tag, String message) {}
    static void d(String tag, String message) {}
    static void e(String tag, String message) {}
}
final class Bundle {
    private final java.util.HashMap<String, String> values = new java.util.HashMap<>();
    void putString(String key, String value) { values.put(key, value); }
    String getString(String key) { return values.get(key); }
}
class Context {}
class Service extends Context {
    static final int STOP_FOREGROUND_DETACH = 2;
    void stopForeground(int flags) {}
    void stopForeground(boolean removeNotification) {}
    void startForeground(int id, Notification notification, int type) {}
}
final class Notification {}
final class PendingIntent {}
final class ServiceInfo {
    static final int FOREGROUND_SERVICE_TYPE_SPECIAL_USE = 1;
}
final class UpdateInstaller {
    static boolean installing;
    static boolean isInstalling() { return installing; }
}
final class FormatStyle {
    static final FormatStyle MEDIUM = new FormatStyle();
}
final class StringUtil {
    static String getDateLocalizedUTC(Context context, FormatStyle style, long timestamp) {
        return "date-" + timestamp;
    }
    static CharSequence formatETA(Context context, long millis) { return "eta-" + millis; }
}
final class Formatter {
    static String formatFileSize(Context context, long bytes) { return Long.toString(bytes); }
}
final class NumberFormat {
    static NumberFormat getPercentInstance() { return new NumberFormat(); }
    String format(double value) { return Double.toString(value); }
}
final class R {
    static final class string {
        static final int download_starting_notification = 1;
        static final int downloading_notification = 2;
        static final int action_pause = 3;
        static final int action_resume = 4;
        static final int download_paused_notification = 5;
        static final int download_paused_error_notification = 6;
        static final int verifying_download_notification = 7;
        static final int download_completed_notification = 8;
        static final int verification_failed_notification = 9;
        static final int dialog_prepare_zip_message = 10;
        static final int installing_update = 11;
        static final int installing_update_finished = 12;
        static final int reboot = 13;
        static final int installing_update_error = 14;
        static final int installation_suspended_notification = 15;
        static final int text_download_speed = 16;
        static final int finalizing_package = 17;
        static final int preparing_ota_first_boot = 18;
        static final int list_build_version_date = 19;
    }
    static final class drawable {
        static final int ic_notification = 1;
        static final int ic_pause = 2;
    }
}
final class android {
    static final class R {
        static final class drawable {
            static final int stat_sys_download = 1;
            static final int ic_media_pause = 2;
            static final int ic_delete = 3;
            static final int ic_media_play = 4;
            static final int stat_sys_warning = 5;
        }
        static final class string { static final int cancel = 1; }
    }
}
final class File {
    final boolean present;
    final long bytes;
    File(boolean present, long bytes) { this.present = present; this.bytes = bytes; }
    boolean exists() { return present; }
    long length() { return bytes; }
}
final class BigTextStyle {
    String summary = "";
    void setSummaryText(String text) { summary = text; }
    void bigText(String text) {}
    void setBigContentTitle(String text) {}
}
final class Builder {
    final ArrayList<Object> mActions = new ArrayList<>();
    Bundle extras;
    int progress;
    boolean indeterminate;
    boolean ongoing;
    String title = "";
    String text = "";
    Bundle getExtras() {
        if (extras == null) extras = new Bundle();
        return extras;
    }
    Builder setExtras(Bundle bundle) { extras = bundle; return this; }
    Builder setProgress(int max, int value, boolean ind) {
        indeterminate = ind;
        progress = ind ? -1 : value;
        return this;
    }
    Builder setOngoing(boolean value) { ongoing = value; return this; }
    Builder setAutoCancel(boolean value) { return this; }
    Builder setSmallIcon(int icon) { return this; }
    Builder setTicker(String value) { return this; }
    Builder setStyle(BigTextStyle style) { return this; }
    Builder setContentText(String value) { text = value; return this; }
    Builder setContentTitle(String value) { title = value; return this; }
    Builder addAction(int icon, CharSequence label, PendingIntent intent) { return this; }
    Notification build() { return new Notification(); }
}
final class NotificationManager {
    boolean posted;
    int notifications;
    int cancels;
    void notify(int id, Notification notification) { posted = true; notifications++; }
    void cancel(int id) { posted = false; cancels++; }
}
'''

MODEL = r'''
final class Update {
    static final String LOCAL_ID = "local";
    final String downloadId;
    final UpdateStatus status;
    final int progress;
    final long fileSize;
    final long eta;
    final long speed;
    final long timestamp;
    final String version;
    final int installProgress;
    final boolean finalizing;
    final boolean availableOnline;
    final File file;

    Update(String downloadId, UpdateStatus status, int progress, long fileSize, File file,
            boolean availableOnline, long timestamp, String version, long eta, long speed,
            int installProgress, boolean finalizing) {
        this.downloadId = downloadId;
        this.status = status;
        this.progress = progress;
        this.fileSize = fileSize;
        this.file = file;
        this.availableOnline = availableOnline;
        this.timestamp = timestamp;
        this.version = version;
        this.eta = eta;
        this.speed = speed;
        this.installProgress = installProgress;
        this.finalizing = finalizing;
    }
    String getDownloadId() { return downloadId; }
    UpdateStatus getStatus() { return status; }
    int getProgress() { return progress; }
    long getFileSize() { return fileSize; }
    long getEta() { return eta; }
    long getSpeed() { return speed; }
    long getTimestamp() { return timestamp; }
    String getVersion() { return version; }
    int getInstallProgress() { return installProgress; }
    boolean isFinalizing() { return finalizing; }
    boolean isAvailableOnline() { return availableOnline; }
    File getFile() { return file; }
    Update withAvailableOnline(boolean value) { return toBuilder().setAvailableOnline(value).build(); }
    Update withStatus(UpdateStatus value) { return toBuilder().setStatus(value).build(); }
    Builder toBuilder() { return new Builder(this); }

    static final class Builder {
        String downloadId = "";
        UpdateStatus status = UpdateStatus.UNKNOWN;
        int progress;
        long fileSize;
        long eta;
        long speed;
        long timestamp;
        String version = "";
        int installProgress;
        boolean finalizing;
        boolean availableOnline;
        File file;
        Builder(Update update) {
            downloadId = update.downloadId;
            status = update.status;
            progress = update.progress;
            fileSize = update.fileSize;
            eta = update.eta;
            speed = update.speed;
            timestamp = update.timestamp;
            version = update.version;
            installProgress = update.installProgress;
            finalizing = update.finalizing;
            availableOnline = update.availableOnline;
            file = update.file;
        }
        Builder setStatus(UpdateStatus value) { status = value; return this; }
        Builder setProgress(int value) { progress = value; return this; }
        Builder setEta(long value) { eta = value; return this; }
        Builder setSpeed(long value) { speed = value; return this; }
        Builder setAvailableOnline(boolean value) { availableOnline = value; return this; }
        Update build() {
            return new Update(downloadId, status, progress, fileSize, file, availableOnline,
                    timestamp, version, eta, speed, installProgress, finalizing);
        }
    }
}
'''

MAIN = r'''
        staleAndValid();
        cancellation();
        refresh();
        restartAndReboot();
        System.out.println("RESULT ok");
    }
    static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
    static Update update(String id, UpdateStatus status, int progress, boolean online,
            File file, long size, int installProgress) {
        return new Update(id, status, progress, size, file, online, 1797000000L, "24.0-scout",
                0, 0, installProgress, false);
    }
    static void track(UpdaterController controller, Update update, boolean active) {
        UpdaterController.DownloadEntry entry = new UpdaterController.DownloadEntry(update);
        if (active) entry.mDownloadClient = new UpdaterController.DownloadClient();
        controller.mDownloads.put(update.getDownloadId(), entry);
    }
    static void staleAndValid() {
        UpdaterController controller = new UpdaterController();
        UpdaterService service = new UpdaterService(controller);
        File file = new File(true, 400);
        track(controller, update("live", UpdateStatus.DOWNLOADING, 10, true, file, 1000, 0), true);
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "live");
        check(service.mNotificationManager.posted, "status did not post");
        check("live".equals(service.trackedId()), "status did not track live");
        check(service.mNotificationBuilder.title.contains("24.0-scout"), "missing version");
        check(service.mNotificationBuilder.title.contains("date-1797000000"), "missing timestamp");
        controller.mDownloads.get("live").mUpdate =
                controller.getUpdate("live").toBuilder().setProgress(40).build();
        service.onUpdateBroadcast(UpdaterController.ACTION_DOWNLOAD_PROGRESS, "live");
        check(service.mNotificationBuilder.progress == 40, "valid progress");
        String title = service.mNotificationBuilder.title;
        int posts = service.mNotificationManager.notifications;
        int cancels = service.mNotificationManager.cancels;
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "stale");
        check(service.mNotificationBuilder.progress == 40, "stale status changed progress");
        check(title.equals(service.mNotificationBuilder.title), "stale status changed title");
        check("live".equals(service.trackedId()), "stale status changed the tracked update");
        System.out.println("PASS stale-status");
        track(controller, update("old", UpdateStatus.DELETED, 0, true, file, 1000, 0), false);
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "old");
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_REMOVED, "old");
        check("live".equals(service.trackedId()), "old deletion cleared the active update");
        check(service.mNotificationBuilder.progress == 40, "old deletion reset progress");
        check(service.stopped == 0, "old deletion stopped service");
        System.out.println("PASS stale-deletion");
        service.onUpdateBroadcast(UpdaterController.ACTION_DOWNLOAD_PROGRESS, "stale");
        check(service.mNotificationBuilder.progress == 40, "stale progress");
        System.out.println("PASS stale-progress");
        service.onUpdateBroadcast(UpdaterController.ACTION_INSTALL_PROGRESS, "stale");
        check(service.mNotificationBuilder.progress == 40, "stale install progress");
        System.out.println("PASS stale-install");
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, null);
        check(service.mNotificationManager.posted, "null id dropped the notification");
        check(service.mNotificationManager.notifications == posts, "stale path posted");
        check(service.mNotificationManager.cancels == cancels, "stale path cancelled");
        System.out.println("PASS missing-download-id");
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_REMOVED, Update.LOCAL_ID);
        check(service.mNotificationManager.posted, "local removal cleared the ota");
        check("live".equals(service.trackedId()), "local removal retargeted the notification");
        System.out.println("PASS local-removal");
        try {
            service.setNotificationTitle(controller.getUpdate("stale"));
            throw new AssertionError("unpatched title call survived a missing update");
        } catch (NullPointerException crash) {
            boolean inTitle = false;
            for (StackTraceElement element : crash.getStackTrace()) {
                if ("setNotificationTitle".equals(element.getMethodName())) inTitle = true;
            }
            check(inTitle, "crash was not in setNotificationTitle");
        }
        check(service.mNotificationBuilder.progress == 40, "crash changed progress");
        check(service.mNotificationManager.posted, "crash cleared the notification");
        System.out.println("PASS unpatched-crash");

        UpdaterController downloads = new UpdaterController();
        UpdaterService downloading = new UpdaterService(downloads);
        track(downloads, update("live", UpdateStatus.DOWNLOADING, 40, true, file, 1000, 0), true);
        downloading.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "live");
        downloading.onUpdateBroadcast(UpdaterController.ACTION_DOWNLOAD_PROGRESS, "live");
        check(downloading.mNotificationBuilder.progress == 40, "download progress");
        check(downloading.mNotificationBuilder.title.contains("24.0-scout"), "download title");
        check(downloading.mNotificationManager.posted, "download notification");
        System.out.println("PASS valid-download-progress");

        UpdaterController installs = new UpdaterController();
        UpdaterService installing = new UpdaterService(installs);
        track(installs, update("live", UpdateStatus.INSTALLING, 80, true, file, 1000, 15), false);
        installing.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "live");
        check(installing.mNotificationBuilder.progress == 0, "install status kept download progress");
        installing.onUpdateBroadcast(UpdaterController.ACTION_INSTALL_PROGRESS, "live");
        check(installing.mNotificationBuilder.progress == 15, "install progress");
        check(installing.mNotificationBuilder.title.contains("date-1797000000"), "install title");
        System.out.println("PASS valid-install-progress");
    }
    static void cancellation() {
        File file = new File(true, 400);
        UpdaterController online = new UpdaterController();
        UpdaterService service = new UpdaterService(online);
        track(online, update("live", UpdateStatus.DOWNLOADING, 40, true, file, 1000, 0), true);
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "live");
        service.onUpdateBroadcast(UpdaterController.ACTION_DOWNLOAD_PROGRESS, "live");
        online.cancelDownload("live");
        Update cancelled = online.getUpdate("live");
        check(cancelled != null && cancelled.getStatus() == UpdateStatus.DELETED, "online cancel status");
        check(cancelled.getProgress() == 0, "online cancel model progress");
        check(!service.mNotificationManager.posted, "online cancel left the notification");
        check(service.mNotificationBuilder.progress == 0, "online cancel left progress");
        check(service.trackedId() == null, "online cancel left the tracked id");
        check(service.mNotificationStyle.summary == null, "online cancel left the percent");
        System.out.println("PASS cancel-online");
        online.mDownloads.get("live").mUpdate = cancelled.toBuilder().setProgress(40).build();
        service.onUpdateBroadcast(UpdaterController.ACTION_DOWNLOAD_PROGRESS, "live");
        service.onUpdateBroadcast(UpdaterController.ACTION_INSTALL_PROGRESS, "live");
        check(!service.mNotificationManager.posted, "late progress republished");
        check(service.mNotificationBuilder.progress == 0, "late progress restored a percent");
        System.out.println("PASS late-progress-after-cancel");

        UpdaterController offline = new UpdaterController();
        UpdaterService gone = new UpdaterService(offline);
        track(offline, update("live", UpdateStatus.DOWNLOADING, 40, false, file, 1000, 0), true);
        gone.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "live");
        gone.onUpdateBroadcast(UpdaterController.ACTION_DOWNLOAD_PROGRESS, "live");
        offline.cancelDownload("live");
        check(offline.getUpdate("live") == null, "offline cancel kept the entry");
        check(!gone.mNotificationManager.posted, "offline cancel left the notification");
        check(gone.mNotificationBuilder.progress == 0, "offline cancel left progress");
        gone.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "live");
        check(!gone.mNotificationManager.posted, "status after removal republished");
        System.out.println("PASS cancel-offline");
    }
    static void refresh() {
        File file = new File(true, 400);
        UpdaterController controller = new UpdaterController();
        UpdaterService service = new UpdaterService(controller);
        track(controller, update("live", UpdateStatus.DOWNLOADING, 40, true, file, 1000, 0), true);
        track(controller, update("other", UpdateStatus.UNKNOWN, 0, true, null, 0, 0), false);
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "live");
        service.onUpdateBroadcast(UpdaterController.ACTION_DOWNLOAD_PROGRESS, "live");
        controller.setUpdatesAvailableOnline(List.of(), true);
        check(controller.getUpdate("live") != null, "refresh removed the active download");
        check(controller.getUpdate("live").getStatus() == UpdateStatus.DOWNLOADING, "refresh changed download state");
        check(!controller.getUpdate("live").isAvailableOnline(), "refresh left a missing build online");
        check(service.mNotificationManager.posted, "refresh cleared the active notification");
        check(service.mNotificationBuilder.progress == 40, "refresh cleared active progress");
        check("live".equals(service.trackedId()), "refresh retargeted the notification");
        System.out.println("PASS refresh-keeps-download");
        check(controller.getUpdate("other") == null, "refresh kept a non-persistent update");
        System.out.println("PASS refresh-drops-other");
        controller.mDownloads.get("live").mUpdate =
                controller.getUpdate("live").withStatus(UpdateStatus.VERIFICATION_FAILED);
        controller.setUpdatesAvailableOnline(List.of(), true);
        check(controller.getUpdate("live") == null, "refresh kept an expired update");
        check(!service.mNotificationManager.posted, "refresh left a notification for the expired update");
        check(service.mNotificationBuilder.progress == 0, "refresh left stale progress");
        check(service.trackedId() == null, "refresh left the expired id tracked");
        System.out.println("PASS refresh-drops-expired");
    }
    static void restartAndReboot() {
        UpdaterController controller = new UpdaterController();
        UpdaterService service = new UpdaterService(controller);
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "dl");
        service.onUpdateBroadcast(UpdaterController.ACTION_DOWNLOAD_PROGRESS, "dl");
        check(!service.mNotificationManager.posted, "restart posted a missing update");
        check(service.mNotificationBuilder.progress == 0, "restart showed progress");
        check(service.mNotificationBuilder.title.isEmpty(), "restart set a title");
        check(service.mNotificationManager.cancels == 0, "restart cancelled a notification");
        System.out.println("PASS restart-before-load");

        check(UpdateStatus.DOWNLOADING.getPersistentStatus() == 1, "downloading persistence");
        check(UpdateStatus.fromPersistentStatus(1) == UpdateStatus.PAUSED, "reboot status");
        Update paused = update("dl", UpdateStatus.fromPersistentStatus(1), 0, true,
                new File(true, 500), 1000, 0);
        check(controller.normalizeUpdate(paused, true), "paused package was dropped");
        check(controller.normalized.getStatus() == UpdateStatus.PAUSED, "restored status");
        check(controller.normalized.getProgress() == 50, "restored progress");
        check(controller.normalized.getEta() == 0 && controller.normalized.getSpeed() == 0,
                "restored speed");
        track(controller, controller.normalized, false);
        service.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "dl");
        check(service.mNotificationManager.posted, "restored download did not notify");
        check(service.mNotificationBuilder.progress == 50, "notification progress");
        check(service.mNotificationBuilder.title.contains("24.0-scout"), "restored title");
        check(!service.mNotificationBuilder.indeterminate, "restored indeterminate progress");
        System.out.println("PASS reboot-paused-progress");

        Update partial = update("part", UpdateStatus.PAUSED, 90, true, new File(true, 1), 3, 0);
        UpdaterController bytes = new UpdaterController();
        check(bytes.normalizeUpdate(partial, true), "partial package was dropped");
        check(bytes.normalized.getProgress() == 33, "partial byte progress");
        check(bytes.normalized.getStatus() == UpdateStatus.PAUSED, "partial status");
        System.out.println("PASS reboot-partial-bytes");

        Update missing = update("gone", UpdateStatus.PAUSED, 90, false, null, 1000, 0);
        check(!bytes.normalizeUpdate(missing, false), "missing offline package was kept");
        check(bytes.normalized == null, "missing offline package produced state");
        System.out.println("PASS reboot-missing-offline");
        check(bytes.normalizeUpdate(missing, true), "missing online package was dropped");
        check(bytes.normalized.getStatus() == UpdateStatus.UPDATE_AVAILABLE, "missing online status");
        check(bytes.normalized.getProgress() == 0, "missing online progress");
        System.out.println("PASS reboot-missing-online");

        check(UpdateStatus.VERIFIED.getPersistentStatus() == 2, "verified persistence");
        check(UpdateStatus.fromPersistentStatus(2) == UpdateStatus.VERIFIED, "verified restore");
        Update verified = update("ok", UpdateStatus.fromPersistentStatus(2), 0, true,
                new File(true, 1000), 1000, 0);
        check(bytes.normalizeUpdate(verified, true), "verified package was dropped");
        check(bytes.normalized.getStatus() == UpdateStatus.VERIFIED, "verified status");
        check(bytes.normalized.getProgress() == 0, "verified progress");
        UpdaterController done = new UpdaterController();
        UpdaterService note = new UpdaterService(done);
        track(done, verified.toBuilder().setProgress(80).build(), false);
        note.onUpdateBroadcast(UpdaterController.ACTION_UPDATE_STATUS, "ok");
        check(note.mNotificationManager.posted, "verified notification");
        check(note.mNotificationBuilder.progress == 0, "verified notification kept download progress");
        System.out.println("PASS reboot-verified");
    }
'''


if __name__ == '__main__':
    unittest.main(verbosity=2)
