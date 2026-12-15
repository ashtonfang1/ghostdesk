#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>

static NSString *const kUIBaseURL = @"http://127.0.0.1:4780";

@interface AppDelegate : NSObject <NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate>
@property (strong) NSWindow *window;
@property (strong) WKWebView *webView;
@property (strong) NSTask *serverTask;
@property (assign) BOOL serverStarted;
@property (assign) BOOL uiLoaded;
@property (assign) BOOL errorShown;
@end

@implementation AppDelegate

- (NSString *)serverScriptPath {
    return [[[NSBundle mainBundle] resourcePath] stringByAppendingPathComponent:@"ui/session_ui_server.py"];
}

- (NSString *)pythonPath {
    NSArray<NSString *> *candidates = @[@"/usr/bin/python3", @"/opt/homebrew/bin/python3", @"/usr/local/bin/python3"];
    NSFileManager *fm = [NSFileManager defaultManager];
    for (NSString *path in candidates) {
        if ([fm isExecutableFileAtPath:path]) {
            return path;
        }
    }
    return nil;
}

- (void)buildMenu {
    NSMenu *mainMenu = [[NSMenu alloc] init];

    NSMenuItem *appItem = [[NSMenuItem alloc] init];
    [mainMenu addItem:appItem];
    NSMenu *appMenu = [[NSMenu alloc] init];
    [appMenu addItemWithTitle:@"About GhostDesk Sessions" action:@selector(orderFrontStandardAboutPanel:) keyEquivalent:@""];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:@"Hide GhostDesk Sessions" action:@selector(hide:) keyEquivalent:@"h"];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:@"Quit GhostDesk Sessions" action:@selector(terminate:) keyEquivalent:@"q"];
    appItem.submenu = appMenu;

    NSMenuItem *editItem = [[NSMenuItem alloc] init];
    [mainMenu addItem:editItem];
    NSMenu *editMenu = [[NSMenu alloc] initWithTitle:@"Edit"];
    [editMenu addItemWithTitle:@"Copy" action:@selector(copy:) keyEquivalent:@"c"];
    [editMenu addItemWithTitle:@"Select All" action:@selector(selectAll:) keyEquivalent:@"a"];
    editItem.submenu = editMenu;

    NSMenuItem *viewItem = [[NSMenuItem alloc] init];
    [mainMenu addItem:viewItem];
    NSMenu *viewMenu = [[NSMenu alloc] initWithTitle:@"View"];
    NSMenuItem *reloadItem = [[NSMenuItem alloc] initWithTitle:@"Reload" action:@selector(reloadPage:) keyEquivalent:@"r"];
    reloadItem.target = self;
    [viewMenu addItem:reloadItem];
    NSMenuItem *browserItem = [[NSMenuItem alloc] initWithTitle:@"Open in Browser" action:@selector(openInBrowser:) keyEquivalent:@"b"];
    browserItem.target = self;
    [viewMenu addItem:browserItem];
    viewItem.submenu = viewMenu;

    NSMenuItem *windowItem = [[NSMenuItem alloc] init];
    [mainMenu addItem:windowItem];
    NSMenu *windowMenu = [[NSMenu alloc] initWithTitle:@"Window"];
    [windowMenu addItemWithTitle:@"Minimize" action:@selector(performMiniaturize:) keyEquivalent:@"m"];
    [windowMenu addItemWithTitle:@"Close" action:@selector(performClose:) keyEquivalent:@"w"];
    windowItem.submenu = windowMenu;

    NSApp.mainMenu = mainMenu;
    [NSApp setWindowsMenu:windowMenu];
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    [self buildMenu];

    NSRect frame = NSMakeRect(0, 0, 1200, 800);
    NSWindowStyleMask style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                              NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
    self.window = [[NSWindow alloc] initWithContentRect:frame styleMask:style backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"GhostDesk Sessions";
    self.window.minSize = NSMakeSize(880, 600);
    self.window.releasedWhenClosed = NO;
    self.window.delegate = self;
    [self.window center];

    WKWebViewConfiguration *config = [[WKWebViewConfiguration alloc] init];
    config.websiteDataStore = [WKWebsiteDataStore nonPersistentDataStore];
    config.preferences.javaScriptCanOpenWindowsAutomatically = NO;
    self.webView = [[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:config];
    self.webView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    self.webView.navigationDelegate = self;
    [self.window.contentView addSubview:self.webView];

    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];

    [self checkHealthAndLoad:25];
}

- (void)startServer {
    if (self.serverStarted) return;
    self.serverStarted = YES;
    NSString *script = [self serverScriptPath];
    NSString *python = [self pythonPath];
    if (!python || ![[NSFileManager defaultManager] fileExistsAtPath:script]) {
        return;
    }
    NSTask *task = [[NSTask alloc] init];
    task.launchPath = python;
    task.arguments = @[script, @"--port", @"4780", @"--no-open"];
    NSFileHandle *devnull = [NSFileHandle fileHandleForWritingAtPath:@"/dev/null"];
    if (devnull) {
        task.standardOutput = devnull;
        task.standardError = devnull;
    }
    @try {
        [task launch];
        self.serverTask = task;
    } @catch (NSException *exception) {
        (void)exception;
        self.serverTask = nil;
    }
}

- (void)checkHealthAndLoad:(NSInteger)attempts {
    NSURL *url = [NSURL URLWithString:[kUIBaseURL stringByAppendingString:@"/api/health"]];
    NSURLSessionDataTask *task = [[NSURLSession sharedSession] dataTaskWithURL:url
        completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
            (void)data;
            NSInteger status = [response isKindOfClass:[NSHTTPURLResponse class]]
                ? [(NSHTTPURLResponse *)response statusCode] : 0;
            BOOL ok = (error == nil && status == 200);
            dispatch_async(dispatch_get_main_queue(), ^{
                if (ok) {
                    NSString *token = [self currentToken];
                    if (token) {
                        [self loadUIWithToken:token];
                        return;
                    }
                } else if (!self.serverStarted && attempts > 0) {
                    [self startServer];
                }
                if (attempts > 0) {
                    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.3 * NSEC_PER_SEC)),
                                   dispatch_get_main_queue(), ^{
                        [self checkHealthAndLoad:attempts - 1];
                    });
                } else if (!self.uiLoaded) {
                    [self showErrorPage];
                }
            });
        }];
    [task resume];
}

- (NSString *)tokenFilePath {
    return [NSHomeDirectory() stringByAppendingPathComponent:@".ghostdesk_ui_token_4780"];
}

- (NSString *)currentToken {
    NSString *raw = [NSString stringWithContentsOfFile:[self tokenFilePath]
                                             encoding:NSUTF8StringEncoding
                                                error:nil];
    if (!raw) return nil;
    NSString *trimmed = [raw stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    return trimmed.length > 0 ? trimmed : nil;
}

- (void)loadUIWithToken:(NSString *)token {
    if (self.uiLoaded) return;
    self.uiLoaded = YES;
    self.errorShown = NO;
    NSCharacterSet *allowed = [NSCharacterSet URLQueryAllowedCharacterSet];
    NSString *encoded = [token stringByAddingPercentEncodingWithAllowedCharacters:allowed];
    NSString *urlString = [NSString stringWithFormat:@"%@/?token=%@", kUIBaseURL, encoded];
    NSURL *url = [NSURL URLWithString:urlString];
    if (url) {
        [self.webView loadRequest:[NSURLRequest requestWithURL:url]];
    } else {
        [self showErrorPage];
    }
}

- (void)showErrorPage {
    if (self.errorShown) return;
    self.errorShown = YES;
    NSString *html =
        @"<!DOCTYPE html><html><head><meta charset='utf-8'><title>GhostDesk Sessions</title>"
        "<style>body{margin:0;background:#080b13;color:#e7eaf1;font-family:-apple-system,system-ui,sans-serif;"
        "display:flex;align-items:center;justify-content:center;height:100vh}"
        ".box{max-width:460px;padding:36px;text-align:center}.ghost{font-size:64px;line-height:1;margin-bottom:18px}"
        "h1{font-size:22px;margin:0 0 12px}"
        "p{color:#8b93a5;line-height:1.65;margin:0 0 20px;font-size:14px}"
        "kbd{background:#1c2437;border:1px solid rgba(255,255,255,.18);border-radius:6px;padding:1px 6px;font-size:13px}"
        "</style></head>"
        "<body><div class='box'><div class='ghost'>👻</div><h1>GhostDesk Sessions is taking a break</h1>"
        "<p>The local app server did not answer. Check that Python 3 is installed "
        "and GhostDesk is set up, then press <kbd>⌘R</kbd> to try again.</p>"
        "</div></body></html>";
    [self.webView loadHTMLString:html baseURL:nil];
}

- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    (void)webView;
    (void)navigation;
    if (error.code == NSURLErrorCancelled) return;
    [self showErrorPage];
}

- (void)reloadPage:(id)sender {
    (void)sender;
    self.uiLoaded = NO;
    self.errorShown = NO;
    [self checkHealthAndLoad:5];
}

- (void)openInBrowser:(id)sender {
    (void)sender;
    NSString *token = [self currentToken];
    NSString *urlString = [kUIBaseURL stringByAppendingString:@"/"];
    if (token.length > 0) {
        NSCharacterSet *allowed = [NSCharacterSet URLQueryAllowedCharacterSet];
        NSString *encoded = [token stringByAddingPercentEncodingWithAllowedCharacters:allowed];
        urlString = [NSString stringWithFormat:@"%@/?token=%@", kUIBaseURL, encoded];
    }
    NSURL *url = [NSURL URLWithString:urlString];
    if (url) {
        [[NSWorkspace sharedWorkspace] openURL:url];
    }
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    (void)sender;
    return YES;
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    (void)notification;
    if (self.serverTask && self.serverTask.isRunning) {
        [self.serverTask terminate];
    }
}

@end

static AppDelegate *gAppDelegate = nil;

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        gAppDelegate = [[AppDelegate alloc] init];
        app.delegate = gAppDelegate;
        [app run];
    }
    return 0;
}
