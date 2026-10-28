#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <AVFoundation/AVFoundation.h>
#if __has_include(<Python/Python.h>)
#import <Python/Python.h>
#else
#include <Python.h>
#endif
#include <pthread.h>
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

@interface VC : UIViewController <WKNavigationDelegate, WKUIDelegate>
@property (nonatomic, strong) WKWebView *web;
@property (nonatomic, strong) UILabel *tip;
@property (nonatomic, strong) UIButton *retry;
@property (nonatomic, strong) UIButton *logBtn;
@property (nonatomic, strong) NSTimer *timer;
@property (nonatomic) int tries;
@end

@implementation VC
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:10/255.0 green:16/255.0 blue:32/255.0 alpha:1];
    WKWebViewConfiguration *c = [WKWebViewConfiguration new];
    c.allowsInlineMediaPlayback = YES;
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
    if (PortOpen()) {
        [self.timer invalidate];
        self.tip.hidden = YES;
        self.web.hidden = NO;
        [self.web loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%d/", kPort]]]];
        return;
    }
    if (self.tries > 66) {
        [self.timer invalidate];
        self.tip.hidden = NO;
        self.tip.text = @"后端未能在 20 秒内启动。\n可点「查看日志」，或重启 App。";
        self.retry.hidden = NO;
        self.logBtn.hidden = NO;
    }
}

- (void)doRetry { [self startProbe]; }

- (void)showLog {
    NSString *p = [gWork stringByAppendingPathComponent:@"embedded_boot.log"];
    if (![NSFileManager.defaultManager fileExistsAtPath:p]) { self.tip.text = @"还没有日志文件。"; return; }
    UIActivityViewController *a = [[UIActivityViewController alloc] initWithActivityItems:@[[NSURL fileURLWithPath:p]] applicationActivities:nil];
    a.popoverPresentationController.sourceView = self.logBtn;
    [self presentViewController:a animated:YES completion:nil];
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
    if (self.bg != UIBackgroundTaskInvalid) { [a endBackgroundTask:self.bg]; self.bg = UIBackgroundTaskInvalid; }
    [self startAudio];
}
@end

int main(int argc, char *argv[]) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, @"AD"); }
}
