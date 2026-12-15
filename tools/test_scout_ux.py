#!/usr/bin/env python3
"""Host smoke tests for the patched source. Run with the Android tree as argv[1]."""
from pathlib import Path
import subprocess
import sys
import os
import shlex
import tempfile

tree = Path(sys.argv[1])
dialer = (tree / 'packages/apps/Dialer/java/com/android/incallui/call/CallRecorder.java').read_text()
providers = (tree / 'frameworks/base/services/core/java/com/android/server/am/ContentProviderHelper.java').read_text()
lights = (tree / 'frameworks/base/services/core/java/com/android/server/lights/LightsService.java').read_text()
mapper = (tree / 'frameworks/native/libs/ui/Gralloc5.cpp').read_text()


def between(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


java = """
class CallRecorder {
  interface IBinder {}
  interface ICallRecorderService extends IBinder {
    class Stub {
      static ICallRecorderService asInterface(IBinder b) { return (ICallRecorderService)b; }
    }
  }
  static class ComponentName {}
  static class CallRecorderService {}
  static class Intent { Intent(Context c, Class<?> cls) {} }
  interface ServiceConnection {
    void onServiceConnected(ComponentName name, IBinder binder);
    void onServiceDisconnected(ComponentName name);
  }
  static class Context {
    static final int BIND_AUTO_CREATE=1;
    boolean ok=true;
    int unbinds;
    boolean bindService(Intent i, ServiceConnection c, int flag) { return ok; }
    void unbindService(ServiceConnection c) { unbinds++; }
  }
  static class Handler {
    int cancelled;
    void removeCallbacks(Runnable r) { cancelled++; }
  }
  final Context context = new Context();
  boolean initialized;
  ICallRecorderService service;
  Handler handler = new Handler();
  Runnable updateRecordingProgressTask = () -> {};
  boolean isEnabled() { return true; }
""" + between(dialer, '  private final ServiceConnection connection', '  public static CallRecorder getInstance') + between(dialer, '  private void initialize()', '  public boolean startRecording(') + """
  public static void main(String[] args) {
    CallRecorder c = new CallRecorder();
    ICallRecorderService binder = new ICallRecorderService() {};
    c.initialize();
    c.connection.onServiceConnected(null,binder);
    assert c.service == binder;
    c.uninitialize();
    c.uninitialize();
    assert c.service == null && !c.initialized && c.context.unbinds == 1 && c.handler.cancelled == 1;
    c.connection.onServiceConnected(null,binder);
    assert c.service == null;
    c.context.ok=false;
    c.initialize();
    assert !c.initialized;
    c.context.ok=true;
    c.initialize();
    assert c.initialized && c.service == null;
    c.connection.onServiceConnected(null,binder);
    assert c.service == binder;
    c.connection.onServiceDisconnected(null);
    assert c.service == null;
    String auth="com.motorola.camera5.provider.photos.specialtype";
    String camera="com.motorola.camera5", photos="com.google.android.apps.photos";
    assert thaw(auth,camera,photos);
    assert !thaw(auth,camera,null) && !thaw(auth,camera,"other");
    assert !thaw(auth,"other",photos) && !thaw("other",camera,photos);
  }
  static boolean thaw(String name, String pkg, String callingPackage) {
    class Info { String packageName = pkg; }
    Info cpi = new Info();
""" + between(providers, 'if ("com.motorola.camera5.provider.photos.specialtype"', 'mService.unfreezeTemporarily(') + """
      return true;
    }
    return false;
  }
}
"""

# Exercise the actual enumeration loop with IDs deliberately different from types.
light_test = """
class LightTest {
    static class Build { static String DEVICE; }
    static class LightType { static final int BUTTONS = 2; }
    record HwLight(int id, int type) {}
    record LightImpl(Object context, HwLight light) {}
    static java.util.Map<Integer, LightImpl> enumerate(String device) {
        Build.DEVICE = device;
        Object context = null;
        var mLightsById = new java.util.HashMap<Integer, LightImpl>();
        var reported = new HwLight[]{new HwLight(2, 0), new HwLight(7, 2), new HwLight(9, 4)};
        for (HwLight hwLight : reported) {
""" + between(lights, 'for (HwLight hwLight : mVintfLights.get().getLights()) {',
              '        } catch (RemoteException').split('{', 1)[1] + """
        return mLightsById;
    }
    public static void main(String[] args) {
        assert enumerate("scout").keySet().equals(java.util.Set.of(2, 9));
        assert enumerate("other").keySet().equals(java.util.Set.of(2, 7, 9));
    }
}
"""

cpp = """
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <assert.h>
enum class StandardMetadataType { SMPTE2094_50=24 };
struct AIMapper_MetadataType { const char* name; int64_t value; };
struct AIMapper_MetadataTypeDescription { AIMapper_MetadataType metadataType; bool isGettable; };
constexpr int AIMAPPER_ERROR_NONE=0;
constexpr const char* kStandardMetadataName="android.hardware.graphics.common.StandardMetadataType";
struct Mapper {
  struct {
    int rc;
    size_t n;
    AIMapper_MetadataTypeDescription entry;
    int listSupportedMetadataTypes(const AIMapper_MetadataTypeDescription** p, size_t* count) {
      *p=&entry; *count=n; return rc;
    }
  } v5;
};
""" + between(mapper, 'static bool isStandardMetadata(', 'struct DumpBufferResult') + """
bool readSupported(Mapper* mMapper) {
""" + between(mapper, '    static const bool canRead = [mapper = mMapper]', '    if (!canRead)') + """
    return canRead;
}
int main(int argc, char** argv) {
    const char mode=argv[1][0];
    Mapper m{{mode=='e', size_t(mode!='z'),
              {{mode=='v' ? "vendor" : kStandardMetadataName,mode=='u'?23:24}, mode!='w'}}};
    bool expected=mode=='s'||mode=='e'||mode=='z';
    assert(readSupported(&m)==expected);
    m.v5.entry.isGettable=false;
    assert(readSupported(&m)==expected);
}
"""

with tempfile.TemporaryDirectory() as tmp:
    def run(*args):
        subprocess.run(args, cwd=tmp, check=True)

    Path(tmp, 'CallRecorder.java').write_text(java)
    run('javac', 'CallRecorder.java')
    run('java', '-ea', 'CallRecorder')
    Path(tmp, 'LightTest.java').write_text(light_test)
    run('javac', 'LightTest.java')
    run('java', '-ea', 'LightTest')
    Path(tmp, 'mapper.cpp').write_text(cpp)
    run(*shlex.split(os.getenv('CXX', 'c++')), '-std=c++17', 'mapper.cpp', '-o', 'mapper')
    for case in ['supported', 'unsupported', 'vendor', 'write-only', 'error', 'zero']:
        run('./mapper', case)
    print('PASS: recorder lifecycle, provider scope, light enumeration, mapper capability and caching')
