#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <AVFoundation/AVFoundation.h>
#import <LocalAuthentication/LocalAuthentication.h>
#import <UserNotifications/UserNotifications.h>
#import <Security/Security.h>
#if __has_include(<Python/Python.h>)
#import <Python/Python.h>
#else
#include <Python.h>
#endif
#include <pthread.h>
#include <math.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>

static NSString *gWork;
static const int kPort = 8090;

static void CKLog(NSString *s) {
    NSString *p = [gWork stringByAppendingPathComponent:@"embedded_boot.log"];
    NSString *line = [NSString stringWithFormat:@"%@ %@\n", [NSDate date], s];
    NSFileHandle *h = [NSFileHandle fileHandleForWritingAtPath:p];
    if (!h) { [line writeToFile:p atomically:NO encoding:NSUTF8StringEncoding error:nil]; return; }
    [h seekToEndOfFile];
    [h writeData:[line dataUsingEncoding:NSUTF8StringEncoding]];
    [h closeFile];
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

static BOOL PortOpen(void) {
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) return NO;
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons(kPort);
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
+ (NSData *)vaultKeyStore:(NSString **)store {
    NSString *svc = @"com.leohenshuai.ck115.vault";
    NSString *acc = @"aes-key-v1";
    NSDictionary *q = @{ (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
                         (__bridge id)kSecAttrService: svc,
                         (__bridge id)kSecAttrAccount: acc,
                         (__bridge id)kSecReturnData: @YES,
                         (__bridge id)kSecMatchLimit: (__bridge id)kSecMatchLimitOne };
    CFTypeRef out = NULL;
    OSStatus st = SecItemCopyMatching((__bridge CFDictionaryRef)q, &out);
    if (st == errSecSuccess && out) {
        if (store) *store = @"keychain";
        return (__bridge_transfer NSData *)out;
    }
    uint8_t buf[32];
    if (SecRandomCopyBytes(kSecRandomDefault, sizeof buf, buf) != errSecSuccess) return nil;
    NSData *key = [NSData dataWithBytes:buf length:sizeof buf];
    NSDictionary *add = @{ (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
                           (__bridge id)kSecAttrService: svc,
                           (__bridge id)kSecAttrAccount: acc,
                           (__bridge id)kSecValueData: key,
                           (__bridge id)kSecAttrAccessible: (__bridge id)kSecAttrAccessibleWhenUnlockedThisDeviceOnly };
    OSStatus as = SecItemAdd((__bridge CFDictionaryRef)add, NULL);
    if (as == errSecSuccess) { if (store) *store = @"keychain"; return key; }
    NSString *fp = [[NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject stringByAppendingPathComponent:@"115ck"] stringByAppendingPathComponent:@".vault.key"];
    NSData *old = [NSData dataWithContentsOfFile:fp];
    if (old.length == 32) { if (store) *store = @"file"; return old; }
    [key writeToFile:fp options:NSDataWritingAtomic error:nil];
    if (store) *store = @"file";
    return key;
}

- (void)userContentController:(WKUserContentController *)uc didReceiveScriptMessage:(WKScriptMessage *)m replyHandler:(void (^)(id, NSString *))reply {
    NSString *op = [m.body isKindOfClass:NSDictionary.class] ? m.body[@"op"] : nil;
    if (![op isEqualToString:@"key"]) { reply(@{ @"err": @"bad op" }, nil); return; }
    LAContext *ctx = [LAContext new];
    NSError *err = nil;
    void (^deliver)(BOOL) = ^(BOOL noauth) {
        NSString *store = nil;
        NSData *k = [CKAuth vaultKeyStore:&store];
        if (!k) { reply(@{ @"err": @"无法读取密钥" }, nil); return; }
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
    if (![m.body isKindOfClass:NSDictionary.class]) return;
    NSString *name = m.body[@"name"], *b64 = m.body[@"b64"];
    if (![name isKindOfClass:NSString.class] || ![b64 isKindOfClass:NSString.class] || !b64.length) return;
    name = name.lastPathComponent;
    if (!name.length) name = @"115ck_export";
    NSData *d = [[NSData alloc] initWithBase64EncodedString:b64 options:NSDataBase64DecodingIgnoreUnknownCharacters];
    if (!d.length) return;
    NSString *dir = [NSTemporaryDirectory() stringByAppendingPathComponent:@"exports"];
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
        if (!top) return;
        UIActivityViewController *a = [[UIActivityViewController alloc] initWithActivityItems:@[[NSURL fileURLWithPath:path]] applicationActivities:nil];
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
- (void)onForeground;
@end

@implementation VC
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:10/255.0 green:16/255.0 blue:32/255.0 alpha:1];
    WKWebViewConfiguration *c = [WKWebViewConfiguration new];
    c.allowsInlineMediaPlayback = YES;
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
    self.web.hidden = YES;
    [self.view addSubview:self.web];

    self.tip = [[UILabel alloc] initWithFrame:CGRectMake(24, 0, self.view.bounds.size.width - 48, 80)];
    self.tip.center = CGPointMake(self.view.bounds.size.width / 2, self.view.bounds.size.height / 2 - 40);
    self.tip.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleTopMargin | UIViewAutoresizingFlexibleBottomMargin;
    self.tip.textColor = UIColor.whiteColor;
    self.tip.textAlignment = NSTextAlignmentCenter;
    self.tip.numberOfLines = 0;
    self.tip.text = @"正在启动 115CK 后端…";
    [self.view addSubview:self.tip];

    self.retry = [UIButton buttonWithType:UIButtonTypeSystem];
    [self.retry setTitle:@"重试" forState:UIControlStateNormal];
    self.retry.frame = CGRectMake(0, 0, 120, 44);
    self.retry.center = CGPointMake(self.view.bounds.size.width / 2 - 70, self.view.bounds.size.height / 2 + 40);
    self.retry.autoresizingMask = UIViewAutoresizingFlexibleTopMargin | UIViewAutoresizingFlexibleBottomMargin | UIViewAutoresizingFlexibleLeftMargin | UIViewAutoresizingFlexibleRightMargin;
    [self.retry addTarget:self action:@selector(doRetry) forControlEvents:UIControlEventTouchUpInside];
    self.retry.hidden = YES;
    [self.view addSubview:self.retry];

    self.logBtn = [UIButton buttonWithType:UIButtonTypeSystem];
    [self.logBtn setTitle:@"查看日志" forState:UIControlStateNormal];
    self.logBtn.frame = CGRectMake(0, 0, 120, 44);
    self.logBtn.center = CGPointMake(self.view.bounds.size.width / 2 + 70, self.view.bounds.size.height / 2 + 40);
    self.logBtn.autoresizingMask = self.retry.autoresizingMask;
    [self.logBtn addTarget:self action:@selector(showLog) forControlEvents:UIControlEventTouchUpInside];
    self.logBtn.hidden = YES;
    [self.view addSubview:self.logBtn];

    [self startProbe];
}

- (UIStatusBarStyle)preferredStatusBarStyle { return UIStatusBarStyleLightContent; }

- (void)startProbe {
    self.tries = 0;
    self.retry.hidden = YES;
    self.logBtn.hidden = YES;
    self.tip.text = @"正在启动 115CK 后端…";
    [self.timer invalidate];
    self.timer = [NSTimer scheduledTimerWithTimeInterval:0.3 target:self selector:@selector(probe) userInfo:nil repeats:YES];
}

- (void)probe {
    self.tries++;
    if (self.tries > 66) {
        [self.timer invalidate];
        self.probing = NO;
        self.tip.hidden = NO;
        self.tip.text = self.foreign
            ? @"端口 8090 被其他 App 占用（如 ios-mcp），115CK 后端无法接管。\n请先关闭占用 8090 的服务，再点「重试」。"
            : @"后端未能在 20 秒内启动。\n可点「查看日志」，或重启 App。";
        self.retry.hidden = NO;
        self.logBtn.hidden = NO;
        CKLog(self.foreign ? @"probe: gave up, 8090 answered by another app" : @"probe: gave up, backend not up in 20s");
        return;
    }
    if (self.probing || !PortOpen()) return;
    /* 端口通 ≠ 115CK 起来了：别的 App（实测 ios-mcp）也可能监听 8090。
       只认带 X-115CK 响应头的应答，否则继续等，不把别人的 404 当首页加载。 */
    self.probing = YES;
    NSMutableURLRequest *rq = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%d/manifest.webmanifest", kPort]]];
    rq.HTTPMethod = @"HEAD";
    rq.timeoutInterval = 2;
    rq.cachePolicy = NSURLRequestReloadIgnoringLocalCacheData;
    [[NSURLSession.sharedSession dataTaskWithRequest:rq completionHandler:^(NSData *d, NSURLResponse *r, NSError *e) {
        NSString *mark = [r isKindOfClass:NSHTTPURLResponse.class] ? [(NSHTTPURLResponse *)r valueForHTTPHeaderField:@"X-115CK"] : nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            self.probing = NO;
            if (!self.timer.valid) return;
            if (mark.length) {
                [self.timer invalidate];
                CKLog([NSString stringWithFormat:@"probe: 115CK backend v%@ ready", mark]);
                self.tip.hidden = YES;
                self.retry.hidden = YES;
                self.logBtn.hidden = YES;
                self.web.hidden = NO;
                [self.web loadRequest:[self homeReq]];
            } else if (r && !self.foreign) {
                self.foreign = YES;
                CKLog(@"probe: 8090 answered WITHOUT X-115CK (another app owns the port), waiting");
                self.tip.text = @"正在启动 115CK 后端…\n（检测到其他 App 占用 8090，等待接管）";
            }
        });
    }] resume];
}

- (void)doRetry { self.reloads = 0; self.foreign = NO; self.web.hidden = YES; self.tip.hidden = NO; [self startProbe]; }

- (void)showLog {
    NSString *p = [gWork stringByAppendingPathComponent:@"embedded_boot.log"];
    if (![NSFileManager.defaultManager fileExistsAtPath:p]) { self.tip.text = @"还没有日志文件。"; return; }
    UIActivityViewController *a = [[UIActivityViewController alloc] initWithActivityItems:@[[NSURL fileURLWithPath:p]] applicationActivities:nil];
    a.popoverPresentationController.sourceView = self.logBtn;
    [self presentViewController:a animated:YES completion:nil];
}

/* 黑屏自愈：iOS 在后台/内存紧张时会杀掉 WebKit 页面进程，原来没处理 → 页面永远黑着。
   进程被杀、加载失败、或 15 秒内页面没渲染完成，都记日志并自动重载。 */
- (NSURLRequest *)homeReq {
    return [NSURLRequest requestWithURL:[NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%d/", kPort]]];
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
    CKLog(@"web: content process terminated -> reload");
    [webView loadRequest:[self homeReq]];
}
- (void)webView:(WKWebView *)webView didStartProvisionalNavigation:(WKNavigation *)navigation {
    self.loaded = NO;
    [self.watchdog invalidate];
    self.watchdog = [NSTimer scheduledTimerWithTimeInterval:15 target:self selector:@selector(onWatchdog) userInfo:nil repeats:NO];
}
- (void)webView:(WKWebView *)webView didFinishNavigation:(WKNavigation *)navigation {
    self.loaded = YES;
    [self.watchdog invalidate];
    CKLog(@"web: page loaded");
}
- (void)webView:(WKWebView *)webView didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self onLoadError:error];
}
- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self onLoadError:error];
}
- (void)onLoadError:(NSError *)error {
    /* 探测进行中（含因非 115CK 响应被取消的那次导航，WebKit 报 102）由探测负责加载，这里不抢着重载 */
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
    self.web.hidden = YES;
    self.tip.hidden = NO;
    self.tip.text = [NSString stringWithFormat:@"%@。\n可点「重试」，或「查看日志」发给开发者。", why];
    self.retry.hidden = NO;
    self.logBtn.hidden = NO;
}
/* 回到前台时，如果页面进程已被系统回收（URL 变空）就重载 */
- (void)onForeground {
    if (!self.web.hidden && (self.web.URL == nil)) {
        CKLog(@"web: blank on foreground -> reload");
        [self.web loadRequest:[self homeReq]];
    }
}

/* 第二道保险：主页面响应不是 115CK 发的（没有 X-115CK 头）就拒绝显示，回到探测等待，
   避免把别的 App 在 8090 上的 404 JSON 当首页显示成「黑屏」。 */
- (void)webView:(WKWebView *)webView decidePolicyForNavigationResponse:(WKNavigationResponse *)navigationResponse decisionHandler:(void (^)(WKNavigationResponsePolicy))decisionHandler {
    NSURLResponse *r = navigationResponse.response;
    NSString *h = r.URL.host.lowercaseString;
    BOOL local = [h isEqualToString:@"127.0.0.1"] || [h isEqualToString:@"localhost"];
    if (navigationResponse.isForMainFrame && local && [r isKindOfClass:NSHTTPURLResponse.class]) {
        NSString *mark = [(NSHTTPURLResponse *)r valueForHTTPHeaderField:@"X-115CK"];
        if (!mark.length) {
            CKLog([NSString stringWithFormat:@"web: main frame from non-115CK server (HTTP %ld) -> cancel, re-probe", (long)((NSHTTPURLResponse *)r).statusCode]);
            decisionHandler(WKNavigationResponsePolicyCancel);
            [self.watchdog invalidate];
            self.web.hidden = YES;
            self.tip.hidden = NO;
            self.foreign = YES;
            [self startProbe];
            return;
        }
    }
    decisionHandler(WKNavigationResponsePolicyAllow);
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
    gWork = [docs stringByAppendingPathComponent:@"115ck"];
    static CKNotify *gNote0; gNote0 = [CKNotify new];
    UNUserNotificationCenter.currentNotificationCenter.delegate = gNote0;
    [NSFileManager.defaultManager createDirectoryAtPath:gWork withIntermediateDirectories:YES attributes:nil error:nil];
    NSString *logp = [gWork stringByAppendingPathComponent:@"embedded_boot.log"];
    freopen(logp.UTF8String, "a", stdout);
    freopen(logp.UTF8String, "a", stderr);
    SyncBackend();
    setenv("CK115_EMBEDDED", "1", 1);
    setenv("HOME", docs.UTF8String, 1);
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
