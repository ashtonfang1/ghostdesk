// GhostDesk F9 viewer toggle helper.
// Runs as the host user from ~/Library/LaunchAgents/com.ghostdesk.hotkey.plist.
// Press F9 to hide the Screen Sharing viewer; press F9 again to show it.
// It hides only the viewer window; monitor jobs and processes keep running.
// If no viewer is open, F9 asks the GhostDesk CLI to open the default monitor's viewer.

#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>
#import <dispatch/dispatch.h>
#include <string.h>

static EventHotKeyRef gHotKeyRef = NULL;
static NSString *gCLIPath = @"/Users/Shared/ghostdesk/bin/ghostdesk";
static BOOL gOpeningViewer = NO;

static BOOL GhostDeskIsScreenSharing(NSRunningApplication *app) {
    if (app == nil || app.terminated) return NO;
    if ([app.bundleIdentifier isEqualToString:@"com.apple.ScreenSharing"]) return YES;
    NSString *exe = app.executableURL.lastPathComponent;
    if ([exe isEqualToString:@"Screen Sharing"]) return YES;
    if ([app.localizedName isEqualToString:@"Screen Sharing"]) return YES;
    return NO;
}

static NSArray<NSRunningApplication *> *GhostDeskScreenSharingApps(void) {
    NSMutableArray<NSRunningApplication *> *apps = [NSMutableArray array];
    for (NSRunningApplication *app in NSWorkspace.sharedWorkspace.runningApplications) {
        if (GhostDeskIsScreenSharing(app)) [apps addObject:app];
    }
    return apps;
}

static void GhostDeskActivateViewer(void) {
    NSArray<NSRunningApplication *> *apps = GhostDeskScreenSharingApps();
    for (NSRunningApplication *app in apps) {
        [app unhide];
    }
    NSRunningApplication *front = apps.lastObject;
    if (front != nil) {
        [front activateWithOptions:NSApplicationActivateIgnoringOtherApps];
    }
}

static void GhostDeskActivateWhenReady(int attempts) {
    NSArray<NSRunningApplication *> *apps = GhostDeskScreenSharingApps();
    if (apps.count > 0) {
        gOpeningViewer = NO;
        GhostDeskActivateViewer();
        return;
    }
    if (attempts <= 0) {
        gOpeningViewer = NO;
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.5 * NSEC_PER_SEC)),
                   dispatch_get_main_queue(), ^{
        GhostDeskActivateWhenReady(attempts - 1);
    });
}

static void GhostDeskOpenViewer(void) {
    if (![[NSFileManager defaultManager] isExecutableFileAtPath:gCLIPath]) {
        NSLog(@"GhostDesk F9: CLI not executable at %@", gCLIPath);
        gOpeningViewer = NO;
        return;
    }
    NSTask *task = [[NSTask alloc] init];
    task.launchPath = gCLIPath;
    task.arguments = @[@"view"];
    task.standardOutput = [NSFileHandle fileHandleWithNullDevice];
    task.standardError = [NSFileHandle fileHandleWithNullDevice];
    NSError *error = nil;
    if (![task launchAndReturnError:&error]) {
        NSLog(@"GhostDesk F9: could not run '%@ view': %@", gCLIPath, error.localizedDescription);
        gOpeningViewer = NO;
        return;
    }
    GhostDeskActivateWhenReady(10);
}

static void GhostDeskToggleViewer(void) {
    NSArray<NSRunningApplication *> *apps = GhostDeskScreenSharingApps();
    if (apps.count == 0) {
        if (!gOpeningViewer) {
            gOpeningViewer = YES;
            GhostDeskOpenViewer();
        }
        return;
    }
    BOOL anyVisible = NO;
    for (NSRunningApplication *app in apps) {
        if (!app.hidden) {
            anyVisible = YES;
            break;
        }
    }
    if (anyVisible) {
        for (NSRunningApplication *app in apps) {
            if (!app.hidden) {
                if (![app hide]) {
                    NSLog(@"GhostDesk F9: could not hide Screen Sharing (pid %d)", app.processIdentifier);
                }
            }
        }
    } else {
        GhostDeskActivateViewer();
    }
}

static OSStatus GhostDeskHotKeyHandler(EventHandlerCallRef nextHandler, EventRef event, void *userData) {
    (void)nextHandler;
    (void)userData;
    EventHotKeyID hotKeyID;
    OSStatus status = GetEventParameter(event, kEventParamDirectObject, typeEventHotKeyID,
                                        NULL, sizeof(hotKeyID), NULL, &hotKeyID);
    if (status == noErr && hotKeyID.signature == 'GDHK' && hotKeyID.id == 1) {
        GhostDeskToggleViewer();
    }
    return noErr;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        BOOL runOnce = NO;
        for (int i = 1; i < argc; i++) {
            if (strcmp(argv[i], "--cli") == 0 && i + 1 < argc) {
                gCLIPath = [NSString stringWithUTF8String:argv[++i]];
            } else if (strcmp(argv[i], "--toggle") == 0) {
                runOnce = YES;
            }
        }
        if (runOnce) {
            GhostDeskToggleViewer();
            return 0;
        }
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        EventTypeSpec eventType = { kEventClassKeyboard, kEventHotKeyPressed };
        InstallApplicationEventHandler(&GhostDeskHotKeyHandler, 1, &eventType, NULL, NULL);
        EventHotKeyID hotKeyID = { 'GDHK', 1 };
        OSStatus status = RegisterEventHotKey((UInt32)kVK_F9, 0, hotKeyID,
                                              GetApplicationEventTarget(), 0, &gHotKeyRef);
        if (status != noErr) {
            NSLog(@"GhostDesk F9: could not register F9 (status %d). Another app may already use F9.", (int)status);
            return 0;
        }
        NSLog(@"GhostDesk F9: viewer toggle ready.");
        [app run];
    }
    return 0;
}
