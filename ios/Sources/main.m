#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <AVFoundation/AVFoundation.h>
#import <LocalAuthentication/LocalAuthentication.h>
#import <UserNotifications/UserNotifications.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonHMAC.h>
#import <QuartzCore/QuartzCore.h>
#define PY_SSIZE_T_CLEAN
#if __has_include(<Python/Python.h>)
#import <Python/Python.h>
#else
#include <Python.h>
#endif
#include <pthread.h>
#include <math.h>
#include <unistd.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>

static NSString *gWork;
static const int kPort = 8090;
static int gBackendRetryWriteFD = -1;
/* WebView 来源必须固定为 127.0.0.1:8090：localStorage 按来源隔离。
   未实现密文迁移前不采用候补端口，也不读取遗留 actual_port.txt。 */

static void CKLog(NSString *s) {
    NSString *p = [gWork stringByAppendingPathComponent:@"embedded_boot.log"];
    NSString *line = [NSString stringWithFormat:@"%@ %@\n", [NSDate date], s];
    NSFileHandle *h = [NSFileHandle fileHandleForWritingAtPath:p];
    if (!h) { [line writeToFile:p atomically:NO encoding:NSUTF8StringEncoding error:nil]; return; }
    [h seekToEndOfFile];
    [h writeData:[line dataUsingEncoding:NSUTF8StringEncoding]];
    [h closeFile];
}

static BOOL CKPreparePrivateWorkDirectory(NSString *legacy) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSError *error = nil;
    if (![fm createDirectoryAtPath:gWork withIntermediateDirectories:YES
                          attributes:@{NSFileProtectionKey: NSFileProtectionCompleteUntilFirstUserAuthentication}
                               error:&error]) return NO;

    NSArray<NSString *> *files = @[@".vault.key", @"notify_config.json", @"media_hook_config.json",
        @"auto_job_config.json", @"watch_job_config.json", @"ai_config.json", @"notify_center.db",
        @"notify_center.db-wal", @"notify_center.db-shm", @"notify_center.db-journal",
        @"organizer_engine.db", @"organizer_engine.db-wal", @"organizer_engine.db-shm",
        @"organizer_engine.db-journal", @"undo_log.json",
        @"system_notify_queue.jsonl", @"diagnostic_events.jsonl", @"embedded_boot.log"];
    for (NSString *name in files) {
        NSString *oldPath = [legacy stringByAppendingPathComponent:name];
        NSError *readError = nil;
        NSDictionary *attributes = [fm attributesOfItemAtPath:oldPath error:&readError];
        if (!attributes && [readError.domain isEqualToString:NSCocoaErrorDomain] &&
            (readError.code == NSFileNoSuchFileError || readError.code == NSFileReadNoSuchFileError)) continue;
        if (![attributes[NSFileType] isEqualToString:NSFileTypeRegular]) return NO;
        NSString *newPath = [gWork stringByAppendingPathComponent:name];
        if ([fm fileExistsAtPath:newPath] || ![fm moveItemAtPath:oldPath toPath:newPath error:&error]) {
            NSLog(@"115CK private storage migration failed: %@", name);
            return NO;
        }
    }
    return YES;
}

static NSMutableDictionary *CKConfigKeychainQuery(NSString *account) {
    return [@{(__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
              (__bridge id)kSecAttrService: @"com.leohenshuai.ck115.backend-config.v1",
              (__bridge id)kSecAttrAccount: account} mutableCopy];
}

static PyObject *CKConfigRead(PyObject *self, PyObject *args) {
    const char *account;
    if (!PyArg_ParseTuple(args, "s", &account)) return NULL;
    @autoreleasepool {
        NSMutableDictionary *query = CKConfigKeychainQuery([NSString stringWithUTF8String:account]);
        query[(__bridge id)kSecReturnData] = @YES;
        CFTypeRef item = NULL;
        OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)query, &item);
        if (status == errSecItemNotFound) Py_RETURN_NONE;
        NSData *data = CFBridgingRelease(item);
        if (status != errSecSuccess || ![data isKindOfClass:NSData.class]) {
            PyErr_Format(PyExc_RuntimeError, "Keychain config read failed (%d)", (int)status);
            return NULL;
        }
        return PyBytes_FromStringAndSize(data.bytes, (Py_ssize_t)data.length);
    }
}

static PyObject *CKConfigWrite(PyObject *self, PyObject *args) {
    const char *account, *bytes;
    Py_ssize_t length;
    if (!PyArg_ParseTuple(args, "sy#", &account, &bytes, &length)) return NULL;
    @autoreleasepool {
        NSMutableDictionary *query = CKConfigKeychainQuery([NSString stringWithUTF8String:account]);
        NSData *data = [NSData dataWithBytes:bytes length:(NSUInteger)length];
        NSDictionary *update = @{(__bridge id)kSecValueData: data};
        OSStatus status = SecItemUpdate((__bridge CFDictionaryRef)query, (__bridge CFDictionaryRef)update);
        if (status == errSecItemNotFound) {
            query[(__bridge id)kSecValueData] = data;
            query[(__bridge id)kSecAttrAccessible] = (__bridge id)kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly;
            status = SecItemAdd((__bridge CFDictionaryRef)query, NULL);
        }
        if (status != errSecSuccess) {
            PyErr_Format(PyExc_RuntimeError, "Keychain config write failed (%d)", (int)status);
            return NULL;
        }
        Py_RETURN_NONE;
    }
}

static PyMethodDef CKConfigMethods[] = {
    {"read", CKConfigRead, METH_VARARGS, NULL},
    {"write", CKConfigWrite, METH_VARARGS, NULL},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef CKConfigModule = {
    PyModuleDef_HEAD_INIT, "_ck115_keychain", NULL, -1, CKConfigMethods
};

static PyObject *CKConfigInit(void) { return PyModule_Create(&CKConfigModule); }

/* 两端由本进程持有。主线程只发非阻塞唤醒；Python 线程决定何时重新绑定。 */
static void CKPrepareBackendRetry(void) {
    int fds[2];
    if (pipe(fds) == -1) {
        CKLog(@"backend retry: pipe unavailable");
        return;
    }
    int flags = fcntl(fds[1], F_GETFL);
    char descriptor[32];
    snprintf(descriptor, sizeof descriptor, "%d", fds[0]);
    if (flags == -1 || fcntl(fds[1], F_SETFL, flags | O_NONBLOCK) == -1 ||
        setenv("CK115_RETRY_FD", descriptor, 1) == -1) {
        close(fds[0]);
        close(fds[1]);
        CKLog(@"backend retry: setup failed");
        return;
    }
    gBackendRetryWriteFD = fds[1];
}

static void CKRequestBackendRetry(void) {
    if (gBackendRetryWriteFD == -1) return;
    const char wake = 'r';
    ssize_t result;
    do {
        result = write(gBackendRetryWriteFD, &wake, 1);
    } while (result == -1 && errno == EINTR);
    // 写满表示已经有待处理的重试请求。
    if (result == -1 && errno != EAGAIN && errno != EWOULDBLOCK) {
        CKLog(@"backend retry: wake failed");
    }
}

static void SyncBackend(void) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSString *src = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"backend"];
    for (NSString *n in [fm contentsOfDirectoryAtPath:src error:nil]) {
        NSString *d = [gWork stringByAppendingPathComponent:n];
        [fm removeItemAtPath:d error:nil];
        [fm copyItemAtPath:[src stringByAppendingPathComponent:n] toPath:d error:nil];
    }
}

static BOOL PortOpenOn(int port) {
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) return NO;
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons(port);
    a.sin_addr.s_addr = inet_addr("127.0.0.1");
    int r = connect(s, (struct sockaddr *)&a, sizeof a);
    close(s);
    return r == 0;
}

static void *PyThread(void *unused) {
    @autoreleasepool {
        NSString *home = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"python"];
        NSString *script = [gWork stringByAppendingPathComponent:@"proxy115.py"];
        const char *scriptC = script.UTF8String;
        chdir(gWork.UTF8String);
        {
            NSFileManager *fm0 = NSFileManager.defaultManager;
            NSString *os0 = [home stringByAppendingPathComponent:@"lib/python3.13/os.py"];
            NSString *enc0 = [home stringByAppendingPathComponent:@"lib/python3.13/encodings/__init__.py"];
            CKLog([NSString stringWithFormat:@"check: script=%d os.py=%d encodings=%d home=%@", [fm0 fileExistsAtPath:script], [fm0 fileExistsAtPath:os0], [fm0 fileExistsAtPath:enc0], home]);
        }
        setenv("CK115_LOG", [gWork stringByAppendingPathComponent:@"embedded_boot.log"].UTF8String, 1);
        setenv("CK115_SCRIPT", scriptC, 1);
        if (PyImport_AppendInittab("_ck115_keychain", CKConfigInit) == -1) {
            CKLog(@"Python: could not register Keychain storage");
            return NULL;
        }
        CKLog(@"Python: pre-initialize");
        PyPreConfig pre;
        PyPreConfig_InitIsolatedConfig(&pre);
        pre.utf8_mode = 1;
        PyStatus st = Py_PreInitialize(&pre);
        if (PyStatus_Exception(st)) { CKLog([NSString stringWithFormat:@"PreInitialize failed: %s", st.err_msg ? st.err_msg : "?"]); return NULL; }
        PyConfig cfg;
        PyConfig_InitIsolatedConfig(&cfg);
        cfg.buffered_stdio = 0;
        cfg.write_bytecode = 0;
        cfg.install_signal_handlers = 0;
        wchar_t *w = Py_DecodeLocale(home.UTF8String, NULL);
        st = PyConfig_SetString(&cfg, &cfg.home, w);
        PyMem_RawFree(w);
        if (PyStatus_Exception(st)) { CKLog([NSString stringWithFormat:@"set home failed: %s", st.err_msg ? st.err_msg : "?"]); return NULL; }
        {
            NSString *exe0 = NSBundle.mainBundle.executablePath;
            wchar_t *we = Py_DecodeLocale(exe0.UTF8String, NULL);
            st = PyConfig_SetString(&cfg, &cfg.executable, we);
            PyMem_RawFree(we);
            if (PyStatus_Exception(st)) { CKLog([NSString stringWithFormat:@"set executable failed: %s", st.err_msg ? st.err_msg : "?"]); return NULL; }
            CKLog([NSString stringWithFormat:@"executable=%@", exe0]);
        }
        st = PyConfig_Read(&cfg);
        if (PyStatus_Exception(st)) { CKLog([NSString stringWithFormat:@"PyConfig_Read failed: %s", st.err_msg ? st.err_msg : "?"]); return NULL; }
        char portC[16];
        snprintf(portC, sizeof portC, "%d", kPort);
        char *argv[2] = { (char *)scriptC, portC };
        st = PyConfig_SetBytesArgv(&cfg, 2, argv);
        if (PyStatus_Exception(st)) { CKLog([NSString stringWithFormat:@"SetBytesArgv failed: %s", st.err_msg ? st.err_msg : "?"]); return NULL; }
        CKLog(@"Python: initialize");
        st = Py_InitializeFromConfig(&cfg);
        if (PyStatus_Exception(st)) { CKLog([NSString stringWithFormat:@"Initialize failed: %s", st.err_msg ? st.err_msg : "?"]); return NULL; }
        CKLog(@"Python: running proxy115.py");
        int rc = PyRun_SimpleString(
            "import os, sys, traceback\n"
            "lg = open(os.environ['CK115_LOG'], 'a', buffering=1, encoding='utf-8')\n"
            "sys.stdout = lg\n"
            "sys.stderr = lg\n"
            "lg.write('py: version %s platform %s\\n' % (sys.version.split()[0], sys.platform))\n"
            "lg.write('py: sys.path %r\\n' % (sys.path,))\n"
            "lg.write('py: sys.executable %r cwd %r\\n' % (sys.executable, os.getcwd()))\n"
            "sc = os.environ['CK115_SCRIPT']\n"
            "sys.argv = [sc, '8090']\n"
            "sys.path.insert(0, os.path.dirname(sc))\n"
            "try:\n"
            "    import runpy\n"
            "    runpy.run_path(sc, run_name='__main__')\n"
            "    lg.write('py: proxy115 returned normally\\n')\n"
            "except SystemExit as e:\n"
            "    lg.write('py: SystemExit code=%r\\n' % (e.code,))\n"
            "except BaseException:\n"
            "    lg.write('py: EXCEPTION\\n')\n"
            "    traceback.print_exc(file=lg)\n"
            "lg.flush()\n");
        CKLog([NSString stringWithFormat:@"Python exited with code %d", rc]);
    }
    return NULL;
}

static NSData *SilentWav(void) {
    uint32_t sr = 8000, n = sr;
    uint32_t dataLen = n * 2, riff = 36 + dataLen, fmtLen = 16, byteRate = sr * 2;
    uint16_t pcm = 1, ch = 1, align = 2, bits = 16;
    NSMutableData *d = [NSMutableData data];
    [d appendBytes:"RIFF" length:4]; [d appendBytes:&riff length:4]; [d appendBytes:"WAVE" length:4];
    [d appendBytes:"fmt " length:4]; [d appendBytes:&fmtLen length:4];
    [d appendBytes:&pcm length:2]; [d appendBytes:&ch length:2];
    [d appendBytes:&sr length:4]; [d appendBytes:&byteRate length:4];
    [d appendBytes:&align length:2]; [d appendBytes:&bits length:2];
    [d appendBytes:"data" length:4]; [d appendBytes:&dataLen length:4];
    [d increaseLengthBy:dataLen];
    return d;
}

typedef struct { float f0, f1, ms, amp, gap; } CKSeg;

static NSData *CKWav(const CKSeg *s, int n) {
    const int sr = 44100;
    NSMutableData *pcm = [NSMutableData data];
    for (int k = 0; k < n; k++) {
        int len = (int)(s[k].ms * sr / 1000.0f);
        int gap = (int)(s[k].gap * sr / 1000.0f);
        double ph = 0;
        for (int i = 0; i < len; i++) {
            double t = (double)i / (double)len;
            double f = s[k].f0 + (s[k].f1 - s[k].f0) * t;
            ph += 2.0 * M_PI * f / sr;
            double env = (i < 120 ? i / 120.0 : 1.0) * exp(-4.2 * t);
            int16_t v = (int16_t)(sin(ph) * env * s[k].amp * 32000.0);
            [pcm appendBytes:&v length:2];
        }
        int16_t z = 0;
        for (int i = 0; i < gap; i++) [pcm appendBytes:&z length:2];
    }
    uint32_t dataLen = (uint32_t)pcm.length, riff = 36 + dataLen, fmtLen = 16, rate = sr, byteRate = sr * 2;
    uint16_t fmt = 1, ch = 1, align = 2, bits = 16;
    NSMutableData *d = [NSMutableData data];
    [d appendBytes:"RIFF" length:4]; [d appendBytes:&riff length:4]; [d appendBytes:"WAVE" length:4];
    [d appendBytes:"fmt " length:4]; [d appendBytes:&fmtLen length:4];
    [d appendBytes:&fmt length:2]; [d appendBytes:&ch length:2];
    [d appendBytes:&rate length:4]; [d appendBytes:&byteRate length:4];
    [d appendBytes:&align length:2]; [d appendBytes:&bits length:2];
    [d appendBytes:"data" length:4]; [d appendBytes:&dataLen length:4];
    [d appendData:pcm];
    return d;
}

/* ===== 启动身份校验 + 原生桥门禁 =====
   壳每次启动生成随机口令 gBootToken，经环境变量交给后端（不落盘、不写日志）。
   壳发请求时带随机 X-115CK-Nonce，后端回 X-115CK-Proof = HMAC-SHA256(口令, nonce)。
   别的程序即使占了 8090、抄了 X-115CK 头，也算不出 Proof；只有通过校验的页面
   才能调用原生桥（尤其 auth 会返回 CK 解密密钥）。 */
static NSString *gBootToken;
static BOOL gPageVerified;

static NSString *CKRandHex(int n) {
    uint8_t b[64];
    if (n > 64) n = 64;
    if (SecRandomCopyBytes(kSecRandomDefault, n, b) != errSecSuccess) arc4random_buf(b, n);
    NSMutableString *s = [NSMutableString stringWithCapacity:n * 2];
    for (int i = 0; i < n; i++) [s appendFormat:@"%02x", b[i]];
    return s;
}

static NSString *CKHmacHex(NSString *key, NSString *msg) {
    NSData *k = [key dataUsingEncoding:NSUTF8StringEncoding];
    NSData *d = [msg dataUsingEncoding:NSUTF8StringEncoding];
    unsigned char out[CC_SHA256_DIGEST_LENGTH];
    CCHmac(kCCHmacAlgSHA256, k.bytes, k.length, d.bytes, d.length, out);
    NSMutableString *s = [NSMutableString stringWithCapacity:CC_SHA256_DIGEST_LENGTH * 2];
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) [s appendFormat:@"%02x", out[i]];
    return s;
}

static BOOL CKProofOK(NSURLResponse *r, NSString *nonce) {
    if (!gBootToken.length || !nonce.length || ![r isKindOfClass:NSHTTPURLResponse.class]) return NO;
    NSString *p = [(NSHTTPURLResponse *)r valueForHTTPHeaderField:@"X-115CK-Proof"];
    return p.length > 0 && [p.lowercaseString isEqualToString:CKHmacHex(gBootToken, nonce)];
}

static BOOL CKTrustedMessage(WKScriptMessage *m) {
    WKFrameInfo *f = m.frameInfo;
    WKSecurityOrigin *o = f.securityOrigin;
    NSString *h = o.host.lowercaseString;
    BOOL ok = gPageVerified && f.isMainFrame && [o.protocol isEqualToString:@"http"] &&
              ([h isEqualToString:@"127.0.0.1"] || [h isEqualToString:@"localhost"]) && o.port == kPort;
    if (!ok) CKLog([NSString stringWithFormat:@"bridge: rejected %@ from %@://%@:%ld main=%d verified=%d",
                    m.name, o.protocol, o.host, (long)o.port, f.isMainFrame, gPageVerified]);
    return ok;
}

@interface CKBridge : NSObject <WKScriptMessageHandler>
@property (nonatomic, strong) NSMutableDictionary<NSString *, AVAudioPlayer *> *snd;
@property (nonatomic, strong) UIImpactFeedbackGenerator *gLight;
@property (nonatomic, strong) UIImpactFeedbackGenerator *gMedium;
@property (nonatomic, strong) UIImpactFeedbackGenerator *gHeavy;
@property (nonatomic, strong) UIImpactFeedbackGenerator *gSoft;
@property (nonatomic, strong) UIImpactFeedbackGenerator *gRigid;
@property (nonatomic, strong) UISelectionFeedbackGenerator *gSel;
@property (nonatomic, strong) UINotificationFeedbackGenerator *gNote;
@end

@implementation CKBridge
- (void)add:(NSString *)name segs:(const CKSeg *)s n:(int)n vol:(float)v {
    NSError *e = nil;
    AVAudioPlayer *p = [[AVAudioPlayer alloc] initWithData:CKWav(s, n) error:&e];
    if (!p) return;
    p.volume = v;
    [p prepareToPlay];
    self.snd[name] = p;
}

- (instancetype)init {
    if ((self = [super init])) {
        self.gLight = [[UIImpactFeedbackGenerator alloc] initWithStyle:UIImpactFeedbackStyleLight];
        self.gMedium = [[UIImpactFeedbackGenerator alloc] initWithStyle:UIImpactFeedbackStyleMedium];
        self.gHeavy = [[UIImpactFeedbackGenerator alloc] initWithStyle:UIImpactFeedbackStyleHeavy];
        self.gSoft = [[UIImpactFeedbackGenerator alloc] initWithStyle:UIImpactFeedbackStyleSoft];
        self.gRigid = [[UIImpactFeedbackGenerator alloc] initWithStyle:UIImpactFeedbackStyleRigid];
        self.gSel = [UISelectionFeedbackGenerator new];
        self.gNote = [UINotificationFeedbackGenerator new];
        self.snd = [NSMutableDictionary dictionary];
        { CKSeg s[] = {{2400, 1700, 24, 0.9f, 0}}; [self add:@"tap" segs:s n:1 vol:0.55f]; }
        { CKSeg s[] = {{1250, 900, 40, 0.9f, 0}}; [self add:@"tab" segs:s n:1 vol:0.6f]; }
        { CKSeg s[] = {{760, 1180, 70, 0.9f, 0}}; [self add:@"on" segs:s n:1 vol:0.55f]; }
        { CKSeg s[] = {{1000, 640, 70, 0.9f, 0}}; [self add:@"off" segs:s n:1 vol:0.55f]; }
        { CKSeg s[] = {{520, 880, 110, 0.8f, 0}}; [self add:@"open" segs:s n:1 vol:0.5f]; }
        { CKSeg s[] = {{880, 520, 100, 0.8f, 0}}; [self add:@"close" segs:s n:1 vol:0.5f]; }
        { CKSeg s[] = {{880, 880, 70, 0.8f, 18}, {1318, 1318, 120, 0.8f, 0}}; [self add:@"success" segs:s n:2 vol:0.55f]; }
        { CKSeg s[] = {{700, 700, 60, 0.8f, 45}, {700, 700, 60, 0.8f, 0}}; [self add:@"warn" segs:s n:2 vol:0.55f]; }
        { CKSeg s[] = {{330, 230, 170, 0.9f, 30}, {250, 170, 210, 0.9f, 0}}; [self add:@"error" segs:s n:2 vol:0.6f]; }
        [self.gLight prepare]; [self.gMedium prepare]; [self.gSel prepare];
    }
    return self;
}

- (void)haptic:(NSString *)h {
    UIImpactFeedbackGenerator *g = nil;
    if ([h isEqualToString:@"light"]) g = self.gLight;
    else if ([h isEqualToString:@"medium"]) g = self.gMedium;
    else if ([h isEqualToString:@"heavy"]) g = self.gHeavy;
    else if ([h isEqualToString:@"soft"]) g = self.gSoft;
    else if ([h isEqualToString:@"rigid"]) g = self.gRigid;
    if (g) { [g impactOccurred]; [g prepare]; return; }
    if ([h isEqualToString:@"select"]) { [self.gSel selectionChanged]; [self.gSel prepare]; return; }
    if ([h isEqualToString:@"success"]) [self.gNote notificationOccurred:UINotificationFeedbackTypeSuccess];
    else if ([h isEqualToString:@"warning"]) [self.gNote notificationOccurred:UINotificationFeedbackTypeWarning];
    else if ([h isEqualToString:@"error"]) [self.gNote notificationOccurred:UINotificationFeedbackTypeError];
}

- (void)userContentController:(WKUserContentController *)uc didReceiveScriptMessage:(WKScriptMessage *)m {
    if (!CKTrustedMessage(m)) return;
    if (![m.body isKindOfClass:NSDictionary.class]) return;
    NSString *h = m.body[@"h"], *s = m.body[@"s"];
    if ([h isKindOfClass:NSString.class]) [self haptic:h];
    if ([s isKindOfClass:NSString.class]) {
        AVAudioPlayer *p = self.snd[s];
        if (p) { p.currentTime = 0; [p play]; }
    }
}
@end

@interface CKNotify : NSObject <WKScriptMessageHandler, UNUserNotificationCenterDelegate>
@property (nonatomic) BOOL asked;
@end

@implementation CKNotify
- (void)ensureAuth:(void (^)(BOOL))done {
    UNUserNotificationCenter *c = UNUserNotificationCenter.currentNotificationCenter;
    c.delegate = self;
    [c getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings *s) {
        if (s.authorizationStatus == UNAuthorizationStatusAuthorized || s.authorizationStatus == UNAuthorizationStatusProvisional) { done(YES); return; }
        if (s.authorizationStatus == UNAuthorizationStatusDenied) { done(NO); return; }
        [c requestAuthorizationWithOptions:(UNAuthorizationOptionAlert | UNAuthorizationOptionSound | UNAuthorizationOptionBadge) completionHandler:^(BOOL g, NSError *e) { done(g); }];
    }];
}
- (void)userContentController:(WKUserContentController *)uc didReceiveScriptMessage:(WKScriptMessage *)m {
    if (!CKTrustedMessage(m)) return;
    if (![m.body isKindOfClass:NSDictionary.class]) return;
    NSString *title = m.body[@"title"], *body = m.body[@"body"], *nid = m.body[@"id"], *stage = m.body[@"stage"];
    if (![title isKindOfClass:NSString.class]) title = @"115CK";
    if (![body isKindOfClass:NSString.class]) body = @"";
    if (![nid isKindOfClass:NSString.class]) nid = [NSUUID UUID].UUIDString;
    [self ensureAuth:^(BOOL ok) {
        if (!ok) return;
        UNMutableNotificationContent *ct = [UNMutableNotificationContent new];
        ct.title = title;
        ct.body = body;
        ct.sound = UNNotificationSound.defaultSound;
        if ([stage isEqualToString:@"error"] || [stage isEqualToString:@"attention"]) {
            if (@available(iOS 15.0, *)) ct.interruptionLevel = UNNotificationInterruptionLevelTimeSensitive;
        }
        UNNotificationRequest *rq = [UNNotificationRequest requestWithIdentifier:nid content:ct trigger:nil];
        [UNUserNotificationCenter.currentNotificationCenter addNotificationRequest:rq withCompletionHandler:nil];
    }];
}
- (void)userNotificationCenter:(UNUserNotificationCenter *)center willPresentNotification:(UNNotification *)n withCompletionHandler:(void (^)(UNNotificationPresentationOptions))h {
    h(UNNotificationPresentationOptionBanner | UNNotificationPresentationOptionList | UNNotificationPresentationOptionSound);
}
@end

@interface CKAuth : NSObject <WKScriptMessageHandlerWithReply>
@end

@implementation CKAuth
+ (NSData *)vaultKeyStore:(NSString **)store allowCreate:(BOOL)allowCreate {
    @synchronized(self) {
        if (store) *store = @"keychain-error";
        NSString *svc = @"com.leohenshuai.ck115.vault";
        NSString *acc = @"aes-key-v1";
        NSDictionary *q = @{ (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
                             (__bridge id)kSecAttrService: svc,
                             (__bridge id)kSecAttrAccount: acc,
                             (__bridge id)kSecReturnData: @YES,
                             (__bridge id)kSecMatchLimit: (__bridge id)kSecMatchLimitOne };
        NSData *(^readKey)(OSStatus *) = ^NSData *(OSStatus *status) {
            CFTypeRef out = NULL;
            *status = SecItemCopyMatching((__bridge CFDictionaryRef)q, &out);
            if (*status != errSecSuccess) {
                if (out) CFRelease(out);
                return nil;
            }
            id value = out ? CFBridgingRelease(out) : nil;
            return [value isKindOfClass:NSData.class] ? value : nil;
        };
        OSStatus st = errSecSuccess;
        NSData *existing = readKey(&st);
        CKLog([NSString stringWithFormat:@"vault-diag: keychain-read %d", (int)st]);
        // 权限/锁屏/临时错误不等于「无条目」，不得因此生成替代密钥。
        if (st != errSecSuccess && st != errSecItemNotFound) {
            CKLog([NSString stringWithFormat:@"vault: Keychain read unavailable status=%d; legacy file untouched", (int)st]);
            return nil;
        }
        if (st == errSecSuccess && existing.length != 32) {
            CKLog(@"vault: invalid Keychain key length; no overwrite");
            return nil;
        }
        NSFileManager *fm = NSFileManager.defaultManager;
        NSString *fp = [gWork stringByAppendingPathComponent:@".vault.key"];
        NSError *legacyError = nil;
        NSData *legacy = [NSData dataWithContentsOfFile:fp options:0 error:&legacyError];
        BOOL hasLegacy = legacy != nil;
        BOOL legacyAbsent = [legacyError.domain isEqualToString:NSCocoaErrorDomain] &&
            (legacyError.code == NSFileNoSuchFileError || legacyError.code == NSFileReadNoSuchFileError);
        if ((!hasLegacy && !legacyAbsent) || (hasLegacy && legacy.length != 32)) {
            CKLog(@"vault: legacy key unreadable or invalid; preserved");
            return nil;
        }
        if (existing && legacy && ![existing isEqualToData:legacy]) {
            CKLog(@"vault: Keychain and legacy key disagree; both preserved, recovery required");
            return nil;
        }
        NSData *candidate = existing ?: legacy;
        if (!candidate) {
            if (!allowCreate) {
                if (store) *store = @"key-missing";
                CKLog(@"vault-diag: missing-no-create");
                return nil;
            }
            uint8_t buf[32];
            if (SecRandomCopyBytes(kSecRandomDefault, sizeof buf, buf) != errSecSuccess) return nil;
            candidate = [NSData dataWithBytes:buf length:sizeof buf];
        }
        if (!existing) {
            NSDictionary *add = @{ (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
                                   (__bridge id)kSecAttrService: svc,
                                   (__bridge id)kSecAttrAccount: acc,
                                   (__bridge id)kSecValueData: candidate,
                                   (__bridge id)kSecAttrAccessible: (__bridge id)kSecAttrAccessibleWhenUnlockedThisDeviceOnly };
            OSStatus added = SecItemAdd((__bridge CFDictionaryRef)add, NULL);
            if (added != errSecSuccess && added != errSecDuplicateItem) {
                CKLog([NSString stringWithFormat:@"vault: persist key failed status=%d; legacy preserved", (int)added]);
                return nil;
            }
        }
        // 包括 duplicate 在内都必须回读核对；duplicate 本身并不证明值相同。
        OSStatus verifiedStatus = errSecSuccess;
        NSData *verified = readKey(&verifiedStatus);
        if (verifiedStatus != errSecSuccess || verified.length != 32 || ![verified isEqualToData:candidate]) {
            CKLog(@"vault: key read-back mismatch/unavailable; legacy preserved");
            return nil;
        }
        if (hasLegacy) {
            NSError *removeError = nil;
            if (![fm removeItemAtPath:fp error:&removeError]) {
                CKLog(@"vault: key verified in Keychain; could not remove legacy file, retry next unlock");
            } else {
                CKLog(@"vault: legacy key migrated, read-back verified, legacy file removed");
            }
        }
        CKLog(existing ? @"vault-diag: reused" : (hasLegacy ? @"vault-diag: migrated" : @"vault-diag: created"));
        if (store) *store = @"keychain";
        return verified;
    }
}

- (void)userContentController:(WKUserContentController *)uc didReceiveScriptMessage:(WKScriptMessage *)m replyHandler:(void (^)(id, NSString *))reply {
    if (!CKTrustedMessage(m)) { reply(@{ @"err": @"页面未通过身份校验" }, nil); return; }
    NSDictionary *body = [m.body isKindOfClass:NSDictionary.class] ? m.body : nil;
    NSString *op = body[@"op"];
    if ([op isEqual:@"vault-status"]) {
        NSString *stage = body[@"stage"];
        if ([@[@"verifier-absent", @"verifier-failed", @"verifier-ok", @"verifier-restored"] containsObject:stage ?: @""]) {
            CKLog([@"vault-diag: " stringByAppendingString:stage]);
        }
        reply(@{}, nil);
        return;
    }
    if (![op isEqual:@"key"]) { reply(@{ @"err": @"bad op" }, nil); return; }
    BOOL allowCreate = [body[@"allowCreate"] isEqual:@YES];
    LAContext *ctx = [LAContext new];
    NSError *err = nil;
    void (^deliver)(BOOL) = ^(BOOL noauth) {
        NSString *store = nil;
        NSData *k = [CKAuth vaultKeyStore:&store allowCreate:allowCreate];
        if (!k) {
            reply(@{ @"err": @"无法读取密钥", @"store": store ?: @"" }, nil);
            return;
        }
        reply(@{ @"key": [k base64EncodedStringWithOptions:0], @"store": store ?: @"", @"noauth": @(noauth) }, nil);
    };
    if (![ctx canEvaluatePolicy:LAPolicyDeviceOwnerAuthentication error:&err]) {
        if (err && err.code == LAErrorPasscodeNotSet) {
            dispatch_async(dispatch_get_main_queue(), ^{ deliver(YES); });
        } else {
            NSString *msg = err.localizedDescription ?: @"无法进行身份验证";
            reply(@{ @"err": msg, @"code": @(err ? err.code : 0) }, nil);
        }
        return;
    }
    [ctx evaluatePolicy:LAPolicyDeviceOwnerAuthentication localizedReason:@"解锁 115CK" reply:^(BOOL ok, NSError *e) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (ok) deliver(NO);
            else reply(@{ @"err": e.localizedDescription ?: @"验证未通过", @"code": @(e.code) }, nil);
        });
    }];
}
@end

@interface CKSave : NSObject <WKScriptMessageHandler>
@end

@implementation CKSave
- (void)userContentController:(WKUserContentController *)uc didReceiveScriptMessage:(WKScriptMessage *)m {
    if (!CKTrustedMessage(m)) return;
    if (![m.body isKindOfClass:NSDictionary.class]) return;
    NSString *name = m.body[@"name"], *b64 = m.body[@"b64"];
    if (![name isKindOfClass:NSString.class] || ![b64 isKindOfClass:NSString.class] || !b64.length) return;
    name = name.lastPathComponent;
    if (!name.length) name = @"115ck_export";
    NSData *d = [[NSData alloc] initWithBase64EncodedString:b64 options:NSDataBase64DecodingIgnoreUnknownCharacters];
    if (!d.length) return;
    NSString *dir = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    [NSFileManager.defaultManager createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
    NSString *path = [dir stringByAppendingPathComponent:name];
    if (![d writeToFile:path atomically:YES]) return;
    dispatch_async(dispatch_get_main_queue(), ^{
        UIWindow *w = nil;
        for (UIScene *sc in UIApplication.sharedApplication.connectedScenes) {
            if ([sc isKindOfClass:UIWindowScene.class]) {
                for (UIWindow *x in ((UIWindowScene *)sc).windows) if (x.isKeyWindow) { w = x; break; }
            }
            if (w) break;
        }
        UIViewController *top = w.rootViewController;
        while (top.presentedViewController) top = top.presentedViewController;
        if (!top) { [NSFileManager.defaultManager removeItemAtPath:dir error:nil]; return; }
        UIActivityViewController *a = [[UIActivityViewController alloc] initWithActivityItems:@[[NSURL fileURLWithPath:path]] applicationActivities:nil];
        a.completionWithItemsHandler = ^(UIActivityType type, BOOL completed, NSArray *items, NSError *error) {
            [NSFileManager.defaultManager removeItemAtPath:dir error:nil];
        };
        a.popoverPresentationController.sourceView = top.view;
        a.popoverPresentationController.sourceRect = CGRectMake(top.view.bounds.size.width / 2, top.view.bounds.size.height / 2, 1, 1);
        [top presentViewController:a animated:YES completion:nil];
    });
}
@end

@interface VC : UIViewController <WKNavigationDelegate, WKUIDelegate>
@property (nonatomic, strong) WKWebView *web;
@property (nonatomic, strong) UILabel *tip;
@property (nonatomic, strong) UIButton *retry;
@property (nonatomic, strong) UIButton *logBtn;
@property (nonatomic, strong) NSTimer *timer;
@property (nonatomic) int tries;
@property (nonatomic) int reloads;
@property (nonatomic) BOOL loaded;
@property (nonatomic, strong) NSTimer *watchdog;
@property (nonatomic) BOOL probing;
@property (nonatomic) BOOL foreign;
@property (nonatomic) BOOL badProof;
@property (nonatomic) int heals;
@property (nonatomic, copy) NSString *nonce;
@property (nonatomic, strong) UIView *splash;
@property (nonatomic, strong) UIView *tile;
@property (nonatomic, strong) UIImageView *glyph;
@property (nonatomic, strong) UILabel *titleLb;
@property (nonatomic, strong) CAShapeLayer *ring;
@property (nonatomic, strong) NSArray<CAGradientLayer *> *glows;
- (void)onForeground;
@end

@implementation VC
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:6/255.0 green:8/255.0 blue:14/255.0 alpha:1];
    WKWebViewConfiguration *c = [WKWebViewConfiguration new];
    c.allowsInlineMediaPlayback = YES;
    if (gBootToken.length) {
        NSString *script = [NSString stringWithFormat:
            @"if(location.origin==='http://127.0.0.1:%d'){Object.defineProperty(window,'__ck115NativeSession',{value:'%@',configurable:true});}",
            kPort, CKHmacHex(gBootToken, @"115ck-native-session-v1")];
        [c.userContentController addUserScript:[[WKUserScript alloc] initWithSource:script
            injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
    }
    [c.userContentController addScriptMessageHandler:[CKBridge new] name:@"ck"];
    [c.userContentController addScriptMessageHandlerWithReply:[CKAuth new] contentWorld:WKContentWorld.pageWorld name:@"auth"];
    static CKNotify *gNotify; gNotify = [CKNotify new];
    [c.userContentController addScriptMessageHandler:gNotify name:@"sysnotify"];
    static CKSave *gSave; gSave = [CKSave new];
    [c.userContentController addScriptMessageHandler:gSave name:@"savefile"];
    NSString *shim =
        @"(function(){\n"
        @"  if (window.__ckSaveShim) return; window.__ckSaveShim = true;\n"
        @"  var orig = HTMLAnchorElement.prototype.click;\n"
        @"  HTMLAnchorElement.prototype.click = function () {\n"
        @"    var a = this;\n"
        @"    if (a.hasAttribute(\"download\") && /^blob:/.test(a.href)) {\n"
        @"      fetch(a.href).then(function (r) { return r.blob(); }).then(function (b) {\n"
        @"        var fr = new FileReader();\n"
        @"        fr.onload = function () {\n"
        @"          var u = String(fr.result || \"\");\n"
        @"          window.webkit.messageHandlers.savefile.postMessage({ name: a.getAttribute(\"download\") || \"export\", b64: u.substring(u.indexOf(\",\") + 1) });\n"
        @"        };\n"
        @"        fr.readAsDataURL(b);\n"
        @"      });\n"
        @"      return;\n"
        @"    }\n"
        @"    return orig.apply(this, arguments);\n"
        @"  };\n"
        @"})();\n";
    [c.userContentController addUserScript:[[WKUserScript alloc] initWithSource:shim injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:NO]];
    self.web = [[WKWebView alloc] initWithFrame:self.view.bounds configuration:c];
    self.web.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    self.web.navigationDelegate = self;
    self.web.UIDelegate = self;
    self.web.opaque = NO;
    self.web.backgroundColor = self.view.backgroundColor;
    self.web.scrollView.backgroundColor = self.view.backgroundColor;
    [self.view addSubview:self.web];

    [self buildSplash];

    [self startProbe];
}

- (UIStatusBarStyle)preferredStatusBarStyle { return UIStatusBarStyleLightContent; }

#pragma mark - 启动页（与面容解锁页同底色/同图标块，加载完成后淡出）

static UIColor *CKRGB(int r, int g, int b, CGFloat a) { return [UIColor colorWithRed:r/255.0 green:g/255.0 blue:b/255.0 alpha:a]; }

- (CAGradientLayer *)glowAt:(CGPoint)c radii:(CGSize)rs color:(UIColor *)col {
    CAGradientLayer *g = [CAGradientLayer layer];
    g.type = kCAGradientLayerRadial;
    CGFloat cr, cg, cb, ca;
    [col getRed:&cr green:&cg blue:&cb alpha:&ca];
    g.colors = @[(id)col.CGColor, (id)[UIColor colorWithRed:cr green:cg blue:cb alpha:0].CGColor];
    g.locations = @[@0, @0.7];
    g.startPoint = c;
    g.endPoint = CGPointMake(c.x + rs.width, c.y + rs.height);
    return g;
}

- (void)buildSplash {
    UIColor *bg = CKRGB(6, 8, 14, 1);
    self.splash = [[UIView alloc] initWithFrame:self.view.bounds];
    self.splash.backgroundColor = bg;
    self.splash.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    [self.view addSubview:self.splash];

    self.glows = @[
        [self glowAt:CGPointMake(.22, .18) radii:CGSizeMake(.46, .34) color:CKRGB(59, 130, 246, .44)],
        [self glowAt:CGPointMake(.82, .30) radii:CGSizeMake(.40, .30) color:CKRGB(168, 85, 247, .30)],
        [self glowAt:CGPointMake(.50, .92) radii:CGSizeMake(.50, .36) color:CKRGB(20, 184, 166, .26)] ];
    for (CAGradientLayer *g in self.glows) [self.splash.layer addSublayer:g];

    self.ring = [CAShapeLayer layer];
    self.ring.fillColor = nil;
    self.ring.strokeColor = CKRGB(99, 164, 255, .55).CGColor;
    self.ring.lineWidth = 2;
    [self.splash.layer addSublayer:self.ring];

    self.tile = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 116, 116)];
    self.tile.layer.cornerRadius = 36;
    if (@available(iOS 13.0, *)) self.tile.layer.cornerCurve = kCACornerCurveContinuous;
    self.tile.layer.shadowColor = CKRGB(47, 111, 232, 1).CGColor;
    self.tile.layer.shadowOpacity = .42;
    self.tile.layer.shadowRadius = 22;
    self.tile.layer.shadowOffset = CGSizeMake(0, 18);
    self.tile.layer.shadowPath = [UIBezierPath bezierPathWithRoundedRect:self.tile.bounds cornerRadius:36].CGPath;
    CAGradientLayer *tg = [CAGradientLayer layer];
    tg.frame = self.tile.bounds;
    tg.colors = @[(id)CKRGB(71, 85, 117, 1).CGColor, (id)CKRGB(39, 55, 93, 1).CGColor];
    tg.cornerRadius = 36;
    tg.borderWidth = 1;
    tg.borderColor = CKRGB(255, 255, 255, .22).CGColor;
    [self.tile.layer addSublayer:tg];
    [self.splash addSubview:self.tile];

    UIImage *img = nil;
    if (@available(iOS 13.0, *)) {
        UIImageSymbolConfiguration *cfg = [UIImageSymbolConfiguration configurationWithPointSize:58 weight:UIImageSymbolWeightLight];
        img = [UIImage systemImageNamed:@"faceid" withConfiguration:cfg] ?: [UIImage systemImageNamed:@"lock.shield" withConfiguration:cfg];
    }
    self.glyph = [[UIImageView alloc] initWithImage:img];
    self.glyph.tintColor = CKRGB(228, 239, 255, 1);
    self.glyph.contentMode = UIViewContentModeCenter;
    self.glyph.frame = self.tile.bounds;
    [self.tile addSubview:self.glyph];

    self.titleLb = [UILabel new];
    self.titleLb.text = @"115CK";
    self.titleLb.font = [UIFont systemFontOfSize:28 weight:UIFontWeightBold];
    self.titleLb.textColor = CKRGB(232, 240, 255, 1);
    self.titleLb.textAlignment = NSTextAlignmentCenter;
    [self.splash addSubview:self.titleLb];

    self.tip = [UILabel new];
    self.tip.font = [UIFont systemFontOfSize:14];
    self.tip.numberOfLines = 0;
    self.tip.textAlignment = NSTextAlignmentCenter;
    [self.splash addSubview:self.tip];

    self.retry = [UIButton buttonWithType:UIButtonTypeCustom];
    [self.retry setTitle:@"重试" forState:UIControlStateNormal];
    self.retry.backgroundColor = CKRGB(47, 111, 232, 1);
    [self.retry setTitleColor:UIColor.whiteColor forState:UIControlStateNormal];
    self.retry.titleLabel.font = [UIFont systemFontOfSize:16 weight:UIFontWeightSemibold];
    [self.retry addTarget:self action:@selector(doRetry) forControlEvents:UIControlEventTouchUpInside];

    self.logBtn = [UIButton buttonWithType:UIButtonTypeCustom];
    [self.logBtn setTitle:@"查看日志" forState:UIControlStateNormal];
    self.logBtn.backgroundColor = CKRGB(255, 255, 255, .09);
    [self.logBtn setTitleColor:CKRGB(230, 234, 240, 1) forState:UIControlStateNormal];
    self.logBtn.titleLabel.font = [UIFont systemFontOfSize:16 weight:UIFontWeightMedium];
    self.logBtn.layer.borderWidth = 1;
    self.logBtn.layer.borderColor = CKRGB(255, 255, 255, .12).CGColor;
    [self.logBtn addTarget:self action:@selector(showLog) forControlEvents:UIControlEventTouchUpInside];

    for (UIButton *b in @[self.retry, self.logBtn]) {
        b.layer.cornerRadius = 24;
        b.hidden = YES;
        [self.splash addSubview:b];
    }
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (!self.splash) return;
    CGRect b = self.view.bounds;
    CGFloat W = b.size.width, H = b.size.height;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    CGRect big = CGRectInset(b, -W * 0.2, -H * 0.2);
    for (CAGradientLayer *g in self.glows) g.frame = big;
    self.tile.center = CGPointMake(W / 2, H * 0.36);
    self.ring.bounds = CGRectMake(0, 0, 116, 116);
    self.ring.position = self.tile.center;
    self.ring.path = [UIBezierPath bezierPathWithRoundedRect:self.ring.bounds cornerRadius:36].CGPath;
    [CATransaction commit];
    CGFloat y = CGRectGetMaxY(self.tile.frame) + 24;
    self.titleLb.frame = CGRectMake(24, y, W - 48, 36);
    y = CGRectGetMaxY(self.titleLb.frame) + 6;
    CGSize s = [self.tip sizeThatFits:CGSizeMake(W - 64, CGFLOAT_MAX)];
    self.tip.frame = CGRectMake(32, y, W - 64, ceil(s.height));
    y = CGRectGetMaxY(self.tip.frame) + 22;
    CGFloat bw = MIN(W - 64, 300), gap = 12, w1 = (bw - gap) / 2, x0 = (W - bw) / 2;
    self.retry.frame = CGRectMake(x0, y, w1, 48);
    self.logBtn.frame = CGRectMake(x0 + w1 + gap, y, w1, 48);
}

- (void)setStatus:(NSString *)t level:(int)lv {
    self.tip.text = t;
    self.tip.textColor = lv == 2 ? CKRGB(255, 180, 174, 1) : (lv == 1 ? CKRGB(255, 205, 130, 1) : CKRGB(220, 230, 245, .62));
    [self.view setNeedsLayout];
}

- (void)startSplashAnim {
    if ([self.ring animationForKey:@"pulse"]) return;
    CABasicAnimation *sc = [CABasicAnimation animationWithKeyPath:@"transform.scale"];
    sc.fromValue = @1.0; sc.toValue = @1.3;
    CABasicAnimation *op = [CABasicAnimation animationWithKeyPath:@"opacity"];
    op.fromValue = @0.6; op.toValue = @0.0;
    CAAnimationGroup *grp = [CAAnimationGroup animation];
    grp.animations = @[sc, op];
    grp.duration = 2.4;
    grp.repeatCount = HUGE_VALF;
    grp.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseOut];
    [self.ring addAnimation:grp forKey:@"pulse"];
    CABasicAnimation *br = [CABasicAnimation animationWithKeyPath:@"opacity"];
    br.fromValue = @0.72; br.toValue = @1.0;
    br.duration = 1.3; br.autoreverses = YES; br.repeatCount = HUGE_VALF;
    [self.glyph.layer addAnimation:br forKey:@"breath"];
}

- (void)stopSplashAnim {
    [self.ring removeAllAnimations];
    [self.glyph.layer removeAllAnimations];
}

- (void)showSplash:(NSString *)status level:(int)lv buttons:(BOOL)btn {
    self.splash.hidden = NO;
    self.splash.alpha = 1;
    [self.view bringSubviewToFront:self.splash];
    [self setStatus:status level:lv];
    self.retry.hidden = !btn;
    self.logBtn.hidden = !btn;
    [self startSplashAnim];
}

- (void)hideSplash {
    if (self.splash.hidden) return;
    [UIView animateWithDuration:0.45 delay:0 options:UIViewAnimationOptionCurveEaseOut animations:^{
        self.splash.alpha = 0;
    } completion:^(BOOL fin) {
        if (self.splash.alpha == 0) { self.splash.hidden = YES; [self stopSplashAnim]; }
    }];
}

#pragma mark - 后端探测（认身份，不只看端口）

- (void)startProbe {
    self.tries = 0;
    self.foreign = NO;
    self.badProof = NO;
    [self showSplash:@"正在启动服务…" level:0 buttons:NO];
    [self.timer invalidate];
    self.timer = [NSTimer scheduledTimerWithTimeInterval:0.3 target:self selector:@selector(probe) userInfo:nil repeats:YES];
}

- (void)probe {
    self.tries++;
    if (self.tries > 66) {
        [self.timer invalidate];
        self.probing = NO;
        NSString *m;
        if (self.badProof) m = @"后端身份校验失败（口令不匹配）。\n请重启 App；仍然如此请点「查看日志」。";
        else if (self.foreign) {
            m = gBackendRetryWriteFD >= 0
                ? @"端口 8090 被其他服务占用。\n请先关闭该服务，再点「重试」。"
                : @"端口 8090 被其他服务占用。\n请先关闭该服务，再重启 115CK。";
        }
        else m = @"服务未能在 20 秒内启动。\n可点「重试」或「查看日志」。";
        [self showSplash:m level:2 buttons:YES];
        CKLog([NSString stringWithFormat:@"probe: gave up (foreign=%d badProof=%d)", self.foreign, self.badProof]);
        return;
    }
    if (self.probing) return;
    // TCP 只用于快速判断端口是否开放；身份仍必须由后面的本次启动 HMAC 证明。
    if (!PortOpenOn(kPort)) return;
    self.probing = YES;
    NSString *pn = CKRandHex(16);
    NSMutableURLRequest *rq = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%d/manifest.webmanifest", kPort]]];
    rq.HTTPMethod = @"HEAD";
    rq.timeoutInterval = 2;
    rq.cachePolicy = NSURLRequestReloadIgnoringLocalCacheData;
    [rq setValue:pn forHTTPHeaderField:@"X-115CK-Nonce"];
    [[NSURLSession.sharedSession dataTaskWithRequest:rq completionHandler:^(NSData *d, NSURLResponse *r, NSError *e) {
        NSString *mark = [r isKindOfClass:NSHTTPURLResponse.class] ? [(NSHTTPURLResponse *)r valueForHTTPHeaderField:@"X-115CK"] : nil;
        BOOL proof = CKProofOK(r, pn);
        dispatch_async(dispatch_get_main_queue(), ^{
            self.probing = NO;
            if (!self.timer.valid) return;
            if (proof) {
                [self.timer invalidate];
                CKLog([NSString stringWithFormat:@"probe: 115CK backend v%@ verified", mark]);
                [self setStatus:@"正在载入界面…" level:0];
                [self.web loadRequest:[self homeReq]];
            } else if (mark.length) {
                if (!self.badProof) CKLog(@"probe: 115CK answered but proof invalid");
                self.badProof = YES;
            } else if (r && !self.foreign) {
                self.foreign = YES;
                CKLog([NSString stringWithFormat:@"probe: %d answered by another app (no X-115CK), waiting", kPort]);
                [self setStatus:[NSString stringWithFormat:@"检测到其他 App 占用 %d，等待接管…", kPort] level:1];
            }
        });
    }] resume];
}

- (void)doRetry {
    CKRequestBackendRetry();
    self.reloads = 0;
    self.heals = 0;
    [self startProbe];
}

- (void)showLog {
    NSString *p = [gWork stringByAppendingPathComponent:@"embedded_boot.log"];
    if (![NSFileManager.defaultManager fileExistsAtPath:p]) { [self setStatus:@"还没有日志文件。" level:1]; return; }
    UIActivityViewController *a = [[UIActivityViewController alloc] initWithActivityItems:@[[NSURL fileURLWithPath:p]] applicationActivities:nil];
    a.popoverPresentationController.sourceView = self.logBtn;
    [self presentViewController:a animated:YES completion:nil];
}

#pragma mark - WebView 状态

/* 每次加载都带新的随机 nonce，响应里的 Proof 必须对得上，页面才算「是 115CK 自己的」。 */
- (NSURLRequest *)reqForURL:(NSURL *)u {
    self.nonce = CKRandHex(16);
    NSMutableURLRequest *rq = [NSMutableURLRequest requestWithURL:u];
    rq.cachePolicy = NSURLRequestReloadIgnoringLocalCacheData;
    [rq setValue:self.nonce forHTTPHeaderField:@"X-115CK-Nonce"];
    return rq;
}
- (NSURLRequest *)homeReq {
    return [self reqForURL:[NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%d/", kPort]]];
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
    CKLog(@"web: content process terminated -> reload");
    gPageVerified = NO;
    [self showSplash:@"正在恢复界面…" level:0 buttons:NO];
    [webView loadRequest:[self homeReq]];
}
- (void)webView:(WKWebView *)webView didStartProvisionalNavigation:(WKNavigation *)navigation {
    self.loaded = NO;
    gPageVerified = NO;
    [self.watchdog invalidate];
    self.watchdog = [NSTimer scheduledTimerWithTimeInterval:15 target:self selector:@selector(onWatchdog) userInfo:nil repeats:NO];
}
- (void)webView:(WKWebView *)webView didFinishNavigation:(WKNavigation *)navigation {
    if (!gPageVerified) { CKLog(@"web: finished but page not verified, keep splash"); return; }
    self.loaded = YES;
    [self.watchdog invalidate];
    CKLog(@"web: page loaded");
    /* 原生层再兜底：关掉双指缩放手势，并把缩放比例锁回 1（页面 meta 已禁缩放，这里防系统例外） */
    webView.scrollView.pinchGestureRecognizer.enabled = NO;
    [webView.scrollView setZoomScale:1.0 animated:NO];
    [self hideSplash];
}
- (void)webView:(WKWebView *)webView didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self onLoadError:error];
}
- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self onLoadError:error];
}
- (void)onLoadError:(NSError *)error {
    /* 探测进行中（含因校验失败被取消的那次导航，WebKit 报 102）由探测负责加载，这里不抢着重载 */
    if (error.code == NSURLErrorCancelled || self.timer.valid) return;
    CKLog([NSString stringWithFormat:@"web: load failed %ld %@", (long)error.code, error.localizedDescription]);
    [self.watchdog invalidate];
    self.reloads++;
    if (self.reloads > 3) { [self showStuck:@"页面加载失败"]; return; }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(1.5 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        [self.web loadRequest:[self homeReq]];
    });
}
- (void)onWatchdog {
    if (self.loaded || self.timer.valid) return;
    CKLog(@"web: not loaded after 15s -> reload");
    self.reloads++;
    if (self.reloads > 3) { [self showStuck:@"页面长时间没有显示"]; return; }
    [self.web stopLoading];
    [self.web loadRequest:[self homeReq]];
}
- (void)showStuck:(NSString *)why {
    [self showSplash:[NSString stringWithFormat:@"%@。\n可点「重试」，或「查看日志」发给开发者。", why] level:2 buttons:YES];
}
/* 回到前台时，如果页面进程已被系统回收（URL 变空）就重载 */
- (void)onForeground {
    if (self.splash.hidden && self.web.URL == nil) {
        CKLog(@"web: blank on foreground -> reload");
        gPageVerified = NO;
        [self showSplash:@"正在恢复界面…" level:0 buttons:NO];
        [self.web loadRequest:[self homeReq]];
    }
}

/* 主页面响应必须带正确的 Proof：
   · 有 Proof → 是本次启动的 115CK 后端，放行并允许页面调用原生桥；
   · 有 X-115CK 但没 Proof → 多半是页面 JS 触发的刷新（没带 nonce），带 nonce 重发一次；
   · 都没有 → 别的程序在 8090 上应答（如 ios-mcp 的 404），拒绝显示，回到探测等待。 */
- (void)webView:(WKWebView *)webView decidePolicyForNavigationResponse:(WKNavigationResponse *)navigationResponse decisionHandler:(void (^)(WKNavigationResponsePolicy))decisionHandler {
    NSURLResponse *r = navigationResponse.response;
    NSString *h = r.URL.host.lowercaseString;
    BOOL local = [h isEqualToString:@"127.0.0.1"] || [h isEqualToString:@"localhost"];
    if (!(navigationResponse.isForMainFrame && local && [r isKindOfClass:NSHTTPURLResponse.class])) {
        decisionHandler(WKNavigationResponsePolicyAllow);
        return;
    }
    NSHTTPURLResponse *hr = (NSHTTPURLResponse *)r;
    if (CKProofOK(hr, self.nonce)) {
        gPageVerified = YES;
        self.heals = 0;
        decisionHandler(WKNavigationResponsePolicyAllow);
        return;
    }
    gPageVerified = NO;
    NSString *mark = [hr valueForHTTPHeaderField:@"X-115CK"];
    decisionHandler(WKNavigationResponsePolicyCancel);
    if (mark.length && self.heals < 3) {
        self.heals++;
        CKLog(@"web: main frame from 115CK without valid proof -> reload with nonce");
        [self.web loadRequest:[self reqForURL:r.URL]];
        return;
    }
    CKLog([NSString stringWithFormat:@"web: main frame rejected (HTTP %ld, X-115CK=%@) -> re-probe", (long)hr.statusCode, mark.length ? @"yes" : @"no"]);
    [self.watchdog invalidate];
    [self startProbe];
    if (!mark.length) { self.foreign = YES; [self setStatus:@"检测到其他 App 占用 8090，等待接管…" level:1]; }
}

- (WKWebView *)webView:(WKWebView *)webView createWebViewWithConfiguration:(WKWebViewConfiguration *)configuration forNavigationAction:(WKNavigationAction *)navigationAction windowFeatures:(WKWindowFeatures *)windowFeatures {
    if (!navigationAction.targetFrame.isMainFrame) [webView loadRequest:navigationAction.request];
    return nil;
}

- (void)webView:(WKWebView *)webView runJavaScriptAlertPanelWithMessage:(NSString *)message initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(void))completionHandler {
    UIAlertController *a = [UIAlertController alertControllerWithTitle:nil message:message preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"好" style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) { completionHandler(); }]];
    [self presentViewController:a animated:YES completion:nil];
}

- (void)webView:(WKWebView *)webView runJavaScriptConfirmPanelWithMessage:(NSString *)message initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(BOOL))completionHandler {
    UIAlertController *a = [UIAlertController alertControllerWithTitle:nil message:message preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:^(UIAlertAction *x) { completionHandler(NO); }]];
    [a addAction:[UIAlertAction actionWithTitle:@"确定" style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) { completionHandler(YES); }]];
    [self presentViewController:a animated:YES completion:nil];
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)navigationAction decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler {
    NSURL *u = navigationAction.request.URL;
    NSString *h = u.host.lowercaseString;
    if (navigationAction.targetFrame.isMainFrame && u.scheme.length && ([u.scheme hasPrefix:@"http"]) && h.length && ![h isEqualToString:@"127.0.0.1"] && ![h isEqualToString:@"localhost"]) {
        [UIApplication.sharedApplication openURL:u options:@{} completionHandler:nil];
        decisionHandler(WKNavigationActionPolicyCancel);
        return;
    }
    decisionHandler(WKNavigationActionPolicyAllow);
}
@end

@interface AD : UIResponder <UIApplicationDelegate>
@property (nonatomic, strong) UIWindow *window;
@property (nonatomic, strong) AVAudioPlayer *player;
@property (nonatomic) UIBackgroundTaskIdentifier bg;
@end

@implementation AD
- (void)startAudio {
    NSError *e = nil;
    AVAudioSession *s = AVAudioSession.sharedInstance;
    [s setCategory:AVAudioSessionCategoryPlayback withOptions:AVAudioSessionCategoryOptionMixWithOthers error:&e];
    [s setActive:YES error:&e];
    if (!self.player) {
        self.player = [[AVAudioPlayer alloc] initWithData:SilentWav() error:&e];
        self.player.numberOfLoops = -1;
        self.player.volume = 0.01;
    }
    [self.player play];
}

- (void)onInterrupt:(NSNotification *)n {
    NSNumber *t = n.userInfo[AVAudioSessionInterruptionTypeKey];
    if (t.unsignedIntegerValue == AVAudioSessionInterruptionTypeEnded) [self startAudio];
}

- (BOOL)application:(UIApplication *)app didFinishLaunchingWithOptions:(NSDictionary *)opts {
    NSString *docs = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
    NSString *support = NSSearchPathForDirectoriesInDomains(NSApplicationSupportDirectory, NSUserDomainMask, YES).firstObject;
    gWork = [support stringByAppendingPathComponent:@"115ck"];
    if (!CKPreparePrivateWorkDirectory([docs stringByAppendingPathComponent:@"115ck"])) {
        self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
        UIViewController *failure = [UIViewController new];
        self.window.rootViewController = failure;
        [self.window makeKeyAndVisible];
        UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"无法迁移本机数据"
            message:@"请保留旧数据，检查可用存储后重新打开 115CK。" preferredStyle:UIAlertControllerStyleAlert];
        [alert addAction:[UIAlertAction actionWithTitle:@"好" style:UIAlertActionStyleDefault handler:nil]];
        dispatch_async(dispatch_get_main_queue(), ^{ [failure presentViewController:alert animated:YES completion:nil]; });
        return YES;
    }
    static CKNotify *gNote0; gNote0 = [CKNotify new];
    UNUserNotificationCenter.currentNotificationCenter.delegate = gNote0;
    NSString *logp = [gWork stringByAppendingPathComponent:@"embedded_boot.log"];
    freopen(logp.UTF8String, "a", stdout);
    freopen(logp.UTF8String, "a", stderr);
    SyncBackend();
    gBootToken = CKRandHex(32);
    setenv("CK115_BOOT_TOKEN", gBootToken.UTF8String, 1);
    setenv("CK115_EMBEDDED", "1", 1);
    CKPrepareBackendRetry();
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);
    setenv("SSL_CERT_FILE", [gWork stringByAppendingPathComponent:@"cacert.pem"].UTF8String, 1);
    [self startAudio];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(onInterrupt:) name:AVAudioSessionInterruptionNotification object:nil];

    pthread_attr_t at;
    pthread_attr_init(&at);
    pthread_attr_setstacksize(&at, 16 * 1024 * 1024);
    pthread_t th;
    pthread_create(&th, &at, PyThread, NULL);

    self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    self.window.rootViewController = [VC new];
    [self.window makeKeyAndVisible];
    return YES;
}

- (void)applicationDidEnterBackground:(UIApplication *)a {
    if (self.bg != UIBackgroundTaskInvalid) [a endBackgroundTask:self.bg];
    self.bg = [a beginBackgroundTaskWithExpirationHandler:^{ [a endBackgroundTask:self.bg]; self.bg = UIBackgroundTaskInvalid; }];
    [self startAudio];
}

- (void)applicationDidBecomeActive:(UIApplication *)a {
    if ([self.window.rootViewController isKindOfClass:[VC class]]) [(VC *)self.window.rootViewController onForeground];
    if (self.bg != UIBackgroundTaskInvalid) { [a endBackgroundTask:self.bg]; self.bg = UIBackgroundTaskInvalid; }
    [self startAudio];
}
@end

int main(int argc, char *argv[]) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, @"AD"); }
}
