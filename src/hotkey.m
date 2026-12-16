// GhostDesk F9 viewer toggle and lock helper.
// Runs as the host user from ~/Library/LaunchAgents/com.ghostdesk.hotkey.plist.
// Press F9 to hide the Screen Sharing viewer; press F9 again to show it.
// It also selects View > Adaptive Quality automatically when a Screen Sharing
// viewer opens, so the viewer uses the fastest quality by default.
// While the viewer is visible, the cursor is locked inside the viewer's content
// area: the mouse is disassociated from the cursor and the event tap moves the
// cursor itself from mouse deltas, clamped to the viewer. Hardware mouse motion
// therefore cannot move the cursor out of the viewer. Clicks on the title
// bar/toolbar, hide/close/minimize/quit shortcuts and trackpad Space/Mission
// Control swipes are blocked. Only F9 hides or shows the viewer. F7/F8 and
// other keys pass through to the monitor.
// It hides only the viewer window; monitor jobs and processes keep running.
// If no viewer is open, F9 asks the GhostDesk CLI to open the default monitor's viewer.

#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>
#import <ApplicationServices/ApplicationServices.h>
#import <dispatch/dispatch.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <math.h>
#include <signal.h>
#include <unistd.h>

static EventHotKeyRef gHotKeyRef = NULL;
static NSString *gCLIPath = @"/Users/Shared/ghostdesk/bin/ghostdesk";
static BOOL gOpeningViewer = NO;

static CFMachPortRef gEventTap = NULL;
static CFRunLoopSourceRef gEventTapSource = NULL;
static CFMachPortRef gInputTap = NULL;
static CFRunLoopSourceRef gInputTapSource = NULL;
static BOOL gLocked = NO;
static BOOL gHasLockRect = NO;
static CGRect gLockRect = CGRectZero;
static CGRect gChromeRects[8];
static int gChromeRectCount = 0;
static CGFloat gContentTop = 0;
static BOOL gViewerFullScreen = NO;
static NSTimer *gLockTimer = nil;
static BOOL gAccessibilityPrompted = NO;
static CGRect gLastViewerBounds = CGRectZero;
static BOOL gHidingViewer = NO;
static BOOL gDisassociated = NO;
static CGEventSourceRef gEventSource = NULL;
static BOOL gHasSynthLocation = NO;
static CGPoint gSynthLocation = {0, 0};
static BOOL gHasToggled = NO;
static NSTimeInterval gLastToggleTime = 0;

// CGWarpMouseCursorPosition incorporates the warp distance into the deltas of
// the next mouse-move event. While the mouse is disassociated these warps are
// the only thing that moves the cursor, so the event tap must subtract the
// warp deltas it caused to recover the real device motion (same technique as
// Wine's cocoa_cursorclipping.m).
typedef struct {
    CGEventTimestamp timeBefore;
    CGEventTimestamp timeAfter;
    CGPoint from;
    CGPoint to;
} GhostDeskWarpRecord;

#define kGhostDeskMaxWarpRecords 64
static GhostDeskWarpRecord gWarpRecords[kGhostDeskMaxWarpRecords];
static int gWarpRecordCount = 0;

typedef struct {
    int count;
    CGRect rects[8];
    CGFloat contentTop;
    BOOL fullScreen;
} GhostDeskChromeInfo;

static BOOL gAXCollectInProgress = NO;
static BOOL gChromeNeedsRefresh = NO;

static void GhostDeskToggleViewer(void);
static void GhostDeskRemoveEventTap(void);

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

static BOOL GhostDeskAccessibilityTrusted(BOOL prompt) {
    if (AXIsProcessTrusted()) return YES;
    if (prompt && !gAccessibilityPrompted) {
        gAccessibilityPrompted = YES;
        NSDictionary *options = @{(__bridge NSString *)kAXTrustedCheckOptionPrompt: @YES};
        AXIsProcessTrustedWithOptions((__bridge CFDictionaryRef)options);
        [[NSWorkspace sharedWorkspace] openURL:[NSURL URLWithString:@"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"]];
    }
    return NO;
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

static CGPoint GhostDeskClampPoint(CGPoint point, CGRect rect) {
    CGFloat minX = CGRectGetMinX(rect);
    CGFloat maxX = CGRectGetMaxX(rect) - 1.0;
    CGFloat minY = CGRectGetMinY(rect);
    CGFloat maxY = CGRectGetMaxY(rect) - 1.0;
    if (maxX < minX) maxX = minX;
    if (maxY < minY) maxY = minY;
    if (point.x < minX) point.x = minX;
    if (point.x > maxX) point.x = maxX;
    if (point.y < minY) point.y = minY;
    if (point.y > maxY) point.y = maxY;
    return point;
}

static CGPoint GhostDeskCurrentCursorLocation(void) {
    CGEventRef event = CGEventCreate(NULL);
    if (event == NULL) {
        return gHasSynthLocation ? gSynthLocation : CGPointZero;
    }
    CGPoint location = CGEventGetLocation(event);
    CFRelease(event);
    return location;
}

static CGEventTimestamp GhostDeskNow(void) {
    return (CGEventTimestamp)([[NSProcessInfo processInfo] systemUptime] * 1000000000.0);
}

static void GhostDeskDisableWarpSuppression(void) {
    if (gEventSource == NULL) {
        gEventSource = CGEventSourceCreate(kCGEventSourceStateCombinedSessionState);
    }
    if (gEventSource != NULL) {
        CGEventSourceSetLocalEventsSuppressionInterval(gEventSource, 0.0);
    }
}

// Move the cursor with CGWarpMouseCursorPosition and remember the move so the
// next mouse-move event's warp-induced delta can be cancelled out.
static BOOL GhostDeskWarpCursorTo(CGPoint *newLocation, const CGPoint *currentLocation) {
    CGPoint oldLocation = (currentLocation != NULL) ? *currentLocation : GhostDeskCurrentCursorLocation();
    if (CGPointEqualToPoint(oldLocation, *newLocation)) {
        return YES;
    }
    if (gWarpRecordCount >= kGhostDeskMaxWarpRecords) {
        memmove(&gWarpRecords[0], &gWarpRecords[1],
                sizeof(gWarpRecords[0]) * (kGhostDeskMaxWarpRecords - 1));
        gWarpRecordCount = kGhostDeskMaxWarpRecords - 1;
    }
    GhostDeskWarpRecord *record = &gWarpRecords[gWarpRecordCount];
    record->from = oldLocation;
    record->timeBefore = GhostDeskNow();
    CGError err = CGWarpMouseCursorPosition(*newLocation);
    if (err != kCGErrorSuccess) {
        return NO;
    }
    record->timeAfter = GhostDeskNow();
    *newLocation = GhostDeskCurrentCursorLocation();
    if (!CGPointEqualToPoint(oldLocation, *newLocation)) {
        record->to = *newLocation;
        gWarpRecordCount++;
    }
    return YES;
}

static int GhostDeskWarpsFinishedByEvent(CGEventTimestamp eventTime, CGPoint eventLocation) {
    int count = 0;
    while (count < gWarpRecordCount) {
        GhostDeskWarpRecord *record = &gWarpRecords[count];
        if (record->timeAfter < eventTime ||
            (record->timeBefore <= eventTime && CGPointEqualToPoint(eventLocation, record->to))) {
            count++;
        } else {
            break;
        }
    }
    return count;
}

static void GhostDeskAssociateMouse(void) {
    if (!gDisassociated) return;
    CGError err = CGAssociateMouseAndMouseCursorPosition(true);
    if (err == kCGErrorSuccess) {
        gDisassociated = NO;
        NSLog(@"GhostDesk F9: mouse re-associated with cursor.");
    } else {
        NSLog(@"GhostDesk F9: could not re-associate mouse with cursor (error %d).", (int)err);
    }
}

static void GhostDeskDisassociateMouse(void) {
    if (gDisassociated) return;
    CGError err = CGAssociateMouseAndMouseCursorPosition(false);
    if (err == kCGErrorSuccess) {
        gDisassociated = YES;
        NSLog(@"GhostDesk F9: mouse disassociated from cursor (cursor confined to viewer).");
    } else {
        NSLog(@"GhostDesk F9: could not disassociate mouse from cursor (error %d).", (int)err);
    }
}

static void GhostDeskCleanupMouse(void) {
    if (gDisassociated) {
        CGAssociateMouseAndMouseCursorPosition(true);
        gDisassociated = NO;
    }
    if (gEventSource != NULL) {
        CFRelease(gEventSource);
        gEventSource = NULL;
    }
}

static void GhostDeskSignalHandler(int sig) {
    (void)sig;
    if (gDisassociated) {
        CGAssociateMouseAndMouseCursorPosition(true);
        gDisassociated = NO;
    }
    _exit(0);
}

static BOOL GhostDeskIsChromePoint(CGPoint point) {
    for (int i = 0; i < gChromeRectCount; i++) {
        if (CGRectContainsPoint(gChromeRects[i], point)) return YES;
    }
    return NO;
}

static BOOL GhostDeskShouldBlockKey(CGEventRef event) {
    CGKeyCode keyCode = (CGKeyCode)CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode);
    CGEventFlags flags = CGEventGetFlags(event);
    BOOL cmd = (flags & kCGEventFlagMaskCommand) != 0;
    BOOL opt = (flags & kCGEventFlagMaskAlternate) != 0;
    BOOL ctrl = (flags & kCGEventFlagMaskControl) != 0;
    BOOL shift = (flags & kCGEventFlagMaskShift) != 0;

    if (cmd) {
        switch (keyCode) {
            case kVK_ANSI_Q:      // Cmd+Q quit, Cmd+Shift+Q log out, Cmd+Ctrl+Q lock, Cmd+Option+Q quit all
            case kVK_ANSI_W:      // Cmd+W close window, Cmd+Option+W close all
            case kVK_ANSI_M:      // Cmd+M minimize, Cmd+Option+M minimize all
            case kVK_Space:       // Cmd+Space Spotlight
                return YES;
            case kVK_ANSI_H:      // Cmd+H hide, Cmd+Option+H hide others (Cmd+Shift+H is Finder Home)
                if (!shift) return YES;
                break;
            default:
                break;
        }
        if (opt && keyCode == kVK_ANSI_D) return YES;      // Cmd+Option+D hide/show Dock
        if (opt && keyCode == kVK_Escape) return YES;      // Cmd+Option+Esc force quit
        if (opt && keyCode == kVK_ANSI_X) return YES;      // Screen Sharing Control/Observe toggle
    }
    if (ctrl) {
        switch (keyCode) {
            case kVK_UpArrow:     // Mission Control
            case kVK_DownArrow:   // App Exposé
            case kVK_LeftArrow:   // previous Space
            case kVK_RightArrow:  // next Space
                return YES;
            default:
                break;
        }
    }
    if (!cmd && !opt && !ctrl) {
        switch (keyCode) {
            case kVK_F3:   // Mission Control
            case kVK_F4:   // Launchpad
            case kVK_F11:  // Show Desktop
                return YES;
            default:
                break;
        }
    }
    return NO;
}

static CGEventRef GhostDeskMouseTapCallback(CGEventTapProxy proxy, CGEventType type, CGEventRef event, void *userData) {
    (void)proxy;
    (void)userData;
    if (type == kCGEventTapDisabledByTimeout || type == kCGEventTapDisabledByUserInput) {
        if (!AXIsProcessTrusted()) {
            // Accessibility was revoked. Re-enabling an untrusted active tap can
            // stall the WindowServer, so unlock, re-associate and remove it instead.
            gLocked = NO;
            gHasLockRect = NO;
            gHasSynthLocation = NO;
            dispatch_async(dispatch_get_main_queue(), ^{
                GhostDeskRemoveEventTap();
            });
            return event;
        }
        if (gEventTap != NULL) {
            CGEventTapEnable(gEventTap, true);
        }
        return event;
    }
    if (!gLocked || !gHasLockRect) return event;

    // Mouse move, drag, click and scroll events.
    CGEventTimestamp eventTime = CGEventGetTimestamp(event);
    CGPoint eventLocation = CGEventGetLocation(event);
    CGPoint cursorLocation = GhostDeskCurrentCursorLocation();
    BOOL isMove = (type == kCGEventMouseMoved || type == kCGEventLeftMouseDragged ||
                   type == kCGEventRightMouseDragged || type == kCGEventOtherMouseDragged);

    if (!gHasSynthLocation) {
        gSynthLocation = GhostDeskClampPoint(cursorLocation, gLockRect);
        gHasSynthLocation = YES;
    }

    if (isMove) {
        double deltaX = CGEventGetDoubleValueField(event, kCGMouseEventDeltaX);
        double deltaY = CGEventGetDoubleValueField(event, kCGMouseEventDeltaY);
        int finished = GhostDeskWarpsFinishedByEvent(eventTime, eventLocation);
        for (int i = 0; i < finished; i++) {
            GhostDeskWarpRecord *record = &gWarpRecords[0];
            deltaX -= record->to.x - record->from.x;
            deltaY -= record->to.y - record->from.y;
            if (gWarpRecordCount > 1) {
                memmove(&gWarpRecords[0], &gWarpRecords[1],
                        sizeof(GhostDeskWarpRecord) * (size_t)(gWarpRecordCount - 1));
            }
            gWarpRecordCount--;
        }
        if (finished > 0) {
            CGEventSetDoubleValueField(event, kCGMouseEventDeltaX, deltaX);
            CGEventSetDoubleValueField(event, kCGMouseEventDeltaY, deltaY);
        }
        gSynthLocation.x += deltaX;
        gSynthLocation.y += deltaY;
    }

    gSynthLocation = GhostDeskClampPoint(gSynthLocation, gLockRect);
    GhostDeskWarpCursorTo(&gSynthLocation, &cursorLocation);

    if (isMove) {
        if (!CGPointEqualToPoint(eventLocation, gSynthLocation)) {
            CGEventSetLocation(event, gSynthLocation);
        }
        return event;
    }

    // Clicks and scrolls: gSynthLocation is always inside the lock rect, so a
    // press or scroll can never land on the title bar, toolbar or underlay.
    // Mouse-up is still delivered so the remote session cannot be left with a
    // stuck button. Do not gate on eventLocation: while the mouse is
    // disassociated the event's absolute location can be stale.
    if (GhostDeskIsChromePoint(gSynthLocation)) {
        if (type == kCGEventLeftMouseUp || type == kCGEventRightMouseUp || type == kCGEventOtherMouseUp) {
            if (!CGPointEqualToPoint(eventLocation, gSynthLocation)) {
                CGEventSetLocation(event, gSynthLocation);
            }
            return event;
        }
        return NULL;
    }
    if (!CGPointEqualToPoint(eventLocation, gSynthLocation)) {
        CGEventSetLocation(event, gSynthLocation);
    }
    return event;
}

// Keyboard, F9 and trackpad gesture blocking stay on the session event tap:
// private gesture events (29/30/31) are delivered there, and the session tap
// is the placement that blocked Space/Mission Control swipes previously.
static CGEventRef GhostDeskInputTapCallback(CGEventTapProxy proxy, CGEventType type, CGEventRef event, void *userData) {
    (void)proxy;
    (void)userData;
    if (type == kCGEventTapDisabledByTimeout || type == kCGEventTapDisabledByUserInput) {
        if (!AXIsProcessTrusted()) {
            gLocked = NO;
            gHasLockRect = NO;
            gHasSynthLocation = NO;
            dispatch_async(dispatch_get_main_queue(), ^{
                GhostDeskRemoveEventTap();
            });
            return event;
        }
        if (gInputTap != NULL) {
            CGEventTapEnable(gInputTap, true);
        }
        return event;
    }
    if (!gLocked) return event;

    // Block trackpad system gestures: Spaces, Mission Control, App Exposé,
    // Show Desktop and Launchpad pinch. DockSwipe is HID type 23; newer macOS
    // may use FluidTouchGesture (24) for the same swipes.
    if ((uint32_t)type == 29 || (uint32_t)type == 30 || (uint32_t)type == 31) {
        int64_t hidType = CGEventGetIntegerValueField(event, (CGEventField)110);
        if (hidType == 23 || hidType == 24) {
            return NULL;
        }
        return event;
    }

    if (type == kCGEventKeyDown || type == kCGEventKeyUp) {
        CGKeyCode keyCode = (CGKeyCode)CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode);
        if (keyCode == (CGKeyCode)kVK_F9) {
            if (type == kCGEventKeyDown) {
                int64_t repeat = CGEventGetIntegerValueField(event, kCGKeyboardEventAutorepeat);
                if (repeat == 0) {
                    GhostDeskToggleViewer();
                }
            }
            return NULL;
        }
        if (GhostDeskShouldBlockKey(event)) {
            return NULL;
        }
        return event;
    }
    return event;
}

static void GhostDeskEnsureInputTap(void) {
    if (gInputTap != NULL) {
        if (!AXIsProcessTrusted()) return;
        if (!CGEventTapIsEnabled(gInputTap)) {
            CGEventTapEnable(gInputTap, true);
        }
        return;
    }
    CGEventMask mask = 0;
    mask |= CGEventMaskBit(kCGEventKeyDown);
    mask |= CGEventMaskBit(kCGEventKeyUp);
    mask |= CGEventMaskBit(kCGEventFlagsChanged);
    mask |= (1ULL << 29); // kCGSEventGesture
    mask |= (1ULL << 30); // kCGSEventDockControl
    mask |= (1ULL << 31); // kCGSEventFluidTouchGesture
    gInputTap = CGEventTapCreate(kCGSessionEventTap, kCGHeadInsertEventTap,
                                 kCGEventTapOptionDefault, mask,
                                 GhostDeskInputTapCallback, NULL);
    if (gInputTap == NULL) {
        NSLog(@"GhostDesk F9: could not create input/gesture blocking event tap.");
        return;
    }
    gInputTapSource = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, gInputTap, 0);
    if (gInputTapSource == NULL) {
        CFRelease(gInputTap);
        gInputTap = NULL;
        return;
    }
    CFRunLoopAddSource(CFRunLoopGetMain(), gInputTapSource, kCFRunLoopCommonModes);
    CGEventTapEnable(gInputTap, true);
}

static BOOL GhostDeskEnsureEventTap(void) {
    if (gEventTap != NULL) {
        if (!AXIsProcessTrusted()) {
            GhostDeskRemoveEventTap();
            return NO;
        }
        if (!CGEventTapIsEnabled(gEventTap)) {
            CGEventTapEnable(gEventTap, true);
        }
        GhostDeskEnsureInputTap();
        return YES;
    }
    if (!GhostDeskAccessibilityTrusted(YES)) {
        return NO;
    }
    CGEventMask mask = 0;
    mask |= CGEventMaskBit(kCGEventMouseMoved);
    mask |= CGEventMaskBit(kCGEventLeftMouseDown);
    mask |= CGEventMaskBit(kCGEventLeftMouseUp);
    mask |= CGEventMaskBit(kCGEventRightMouseDown);
    mask |= CGEventMaskBit(kCGEventRightMouseUp);
    mask |= CGEventMaskBit(kCGEventOtherMouseDown);
    mask |= CGEventMaskBit(kCGEventOtherMouseUp);
    mask |= CGEventMaskBit(kCGEventLeftMouseDragged);
    mask |= CGEventMaskBit(kCGEventRightMouseDragged);
    mask |= CGEventMaskBit(kCGEventOtherMouseDragged);
    mask |= CGEventMaskBit(kCGEventScrollWheel);

    // Wine's cursor clipping uses an annotated session tap so the mouse
    // event's location can be rewritten before AppKit assigns it to a window.
    gEventTap = CGEventTapCreate(kCGAnnotatedSessionEventTap, kCGHeadInsertEventTap,
                                 kCGEventTapOptionDefault, mask,
                                 GhostDeskMouseTapCallback, NULL);
    if (gEventTap == NULL) {
        NSLog(@"GhostDesk F9: could not create viewer lock event tap. Grant Accessibility to ghostdesk-hotkey in System Settings -> Privacy & Security -> Accessibility.");
        return NO;
    }
    gEventTapSource = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, gEventTap, 0);
    if (gEventTapSource == NULL) {
        CFRelease(gEventTap);
        gEventTap = NULL;
        return NO;
    }
    CFRunLoopAddSource(CFRunLoopGetMain(), gEventTapSource, kCFRunLoopCommonModes);
    CGEventTapEnable(gEventTap, true);
    GhostDeskEnsureInputTap();
    NSLog(@"GhostDesk F9: viewer lock event tap installed.");
    return YES;
}

static void GhostDeskRemoveEventTap(void) {
    if (gInputTapSource != NULL) {
        CFRunLoopRemoveSource(CFRunLoopGetMain(), gInputTapSource, kCFRunLoopCommonModes);
        CFRelease(gInputTapSource);
        gInputTapSource = NULL;
    }
    if (gInputTap != NULL) {
        CGEventTapEnable(gInputTap, false);
        CFRelease(gInputTap);
        gInputTap = NULL;
    }
    if (gEventTapSource != NULL) {
        CFRunLoopRemoveSource(CFRunLoopGetMain(), gEventTapSource, kCFRunLoopCommonModes);
        CFRelease(gEventTapSource);
        gEventTapSource = NULL;
    }
    if (gEventTap != NULL) {
        CGEventTapEnable(gEventTap, false);
        CFRelease(gEventTap);
        gEventTap = NULL;
    }
    gWarpRecordCount = 0;
    gHasSynthLocation = NO;
    GhostDeskAssociateMouse();
}

static CGDirectDisplayID GhostDeskDisplayForPoint(CGPoint point) {
    CGDirectDisplayID display = 0;
    uint32_t count = 0;
    if (CGGetDisplaysWithPoint(point, 1, &display, &count) == kCGErrorSuccess && count > 0) {
        return display;
    }
    return CGMainDisplayID();
}

static BOOL GhostDeskFindViewerWindow(CGRect *outBounds, pid_t *outPID) {
    NSArray<NSRunningApplication *> *apps = GhostDeskScreenSharingApps();
    if (apps.count == 0) return NO;
    NSMutableSet<NSNumber *> *pids = [NSMutableSet set];
    for (NSRunningApplication *app in apps) {
        if (!app.hidden) [pids addObject:@(app.processIdentifier)];
    }
    if (pids.count == 0) return NO;

    CFArrayRef windowList = CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID);
    if (windowList == NULL) return NO;
    NSArray *windows = (__bridge_transfer NSArray *)windowList;
    CGRect best = CGRectZero;
    pid_t bestPID = 0;
    CGFloat bestArea = 0;
    for (NSDictionary *info in windows) {
        NSNumber *ownerPID = info[(__bridge NSString *)kCGWindowOwnerPID];
        if (ownerPID == nil || ![pids containsObject:ownerPID]) continue;
        NSNumber *layer = info[(__bridge NSString *)kCGWindowLayer];
        if (layer != nil && layer.intValue != 0) continue;
        NSNumber *alpha = info[(__bridge NSString *)kCGWindowAlpha];
        if (alpha != nil && alpha.doubleValue <= 0.01) continue;
        NSDictionary *boundsDict = info[(__bridge NSString *)kCGWindowBounds];
        if (boundsDict == nil) continue;
        CGRect bounds = CGRectZero;
        if (!CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)boundsDict, &bounds)) continue;
        if (bounds.size.width < 200 || bounds.size.height < 150) continue;
        CGDirectDisplayID display = GhostDeskDisplayForPoint(CGPointMake(CGRectGetMidX(bounds), CGRectGetMidY(bounds)));
        CGRect visible = CGRectIntersection(bounds, CGDisplayBounds(display));
        if (CGRectIsNull(visible) || CGRectIsEmpty(visible)) continue;
        CGFloat area = visible.size.width * visible.size.height;
        if (area > bestArea) {
            bestArea = area;
            best = bounds;
            bestPID = ownerPID.intValue;
        }
    }
    if (bestArea <= 0) return NO;
    if (outBounds != NULL) *outBounds = best;
    if (outPID != NULL) *outPID = bestPID;
    return YES;
}

static BOOL GhostDeskGetAXFrame(AXUIElementRef element, CGRect *outFrame) {
    if (element == NULL) return NO;
    CFTypeRef posValue = NULL;
    CFTypeRef sizeValue = NULL;
    BOOL ok = NO;
    if (AXUIElementCopyAttributeValue(element, kAXPositionAttribute, &posValue) == kAXErrorSuccess &&
        AXUIElementCopyAttributeValue(element, kAXSizeAttribute, &sizeValue) == kAXErrorSuccess) {
        CGPoint pos = CGPointZero;
        CGSize size = CGSizeZero;
        if (AXValueGetValue((AXValueRef)posValue, kAXValueCGPointType, &pos) &&
            AXValueGetValue((AXValueRef)sizeValue, kAXValueCGSizeType, &size)) {
            *outFrame = CGRectMake(pos.x, pos.y, size.width, size.height);
            ok = YES;
        }
    }
    if (posValue != NULL) CFRelease(posValue);
    if (sizeValue != NULL) CFRelease(sizeValue);
    return ok;
}

// ---- Adaptive Quality default ----
// Screen Sharing exposes View > Adaptive Quality for Standard connections.
// Selecting it for each viewer keeps its encoding and decoding work low. The
// helper uses the Accessibility permission it already needs for the cursor
// lock and presses the menu item once per viewer process. If the item is not
// available (for example a High Performance connection or while the viewer is
// still connecting), it retries for a short time and leaves the viewer alone.

#define kGhostDeskMaxQualitySlots 8
typedef struct {
    pid_t pid;
    int attempts;
    BOOL done;
    BOOL visible;
    NSTimeInterval nextAttempt;
} GhostDeskQualitySlot;
static GhostDeskQualitySlot gQualitySlots[kGhostDeskMaxQualitySlots];
static BOOL gQualityInFlight = NO;

static BOOL GhostDeskAXItemEnabled(AXUIElementRef item) {
    CFTypeRef value = NULL;
    BOOL enabled = YES;
    if (AXUIElementCopyAttributeValue(item, kAXEnabledAttribute, &value) == kAXErrorSuccess && value != NULL) {
        if (CFGetTypeID(value) == CFBooleanGetTypeID()) {
            enabled = CFBooleanGetValue((CFBooleanRef)value);
        }
        CFRelease(value);
    }
    return enabled;
}

static BOOL GhostDeskAXItemMarked(AXUIElementRef item) {
    CFTypeRef value = NULL;
    BOOL marked = NO;
    if (AXUIElementCopyAttributeValue(item, kAXMenuItemMarkCharAttribute, &value) == kAXErrorSuccess && value != NULL) {
        if (CFGetTypeID(value) == CFStringGetTypeID()) {
            marked = CFStringGetLength((CFStringRef)value) > 0;
        }
        CFRelease(value);
    }
    return marked;
}

// True only for Screen Sharing windows that belong to a GhostDesk monitor viewer
// (the loopback connection shows "localhost" or "ghostdesk"). Personal Screen
// Sharing sessions to other Macs are left unchanged.
static BOOL GhostDeskIsGhostDeskViewer(AXUIElementRef appEl) {
    CFTypeRef windowsValue = NULL;
    if (AXUIElementCopyAttributeValue(appEl, kAXWindowsAttribute, &windowsValue) != kAXErrorSuccess || windowsValue == NULL) return NO;
    BOOL match = NO;
    NSArray *windows = (__bridge NSArray *)windowsValue;
    for (id winObj in windows) {
        AXUIElementRef win = (__bridge AXUIElementRef)winObj;
        const CFStringRef attrs[] = { kAXTitleAttribute, kAXDocumentAttribute, kAXDescriptionAttribute };
        for (int i = 0; i < 3 && !match; i++) {
            CFTypeRef value = NULL;
            if (AXUIElementCopyAttributeValue(win, attrs[i], &value) == kAXErrorSuccess && value != NULL) {
                if (CFGetTypeID(value) == CFStringGetTypeID()) {
                    NSString *text = [(__bridge NSString *)value lowercaseString];
                    if ([text rangeOfString:@"localhost"].location != NSNotFound ||
                        [text rangeOfString:@"ghostdesk"].location != NSNotFound) {
                        match = YES;
                    }
                }
                CFRelease(value);
            }
        }
        if (match) break;
    }
    CFRelease(windowsValue);
    return match;
}

// Returns 1 when Adaptive Quality is active, 0 when the item is not available
// or not enabled yet (or this is not a GhostDesk viewer), and -1 when
// Accessibility is unavailable.
static int GhostDeskApplyAdaptiveQuality(pid_t pid) {
    if (pid <= 0 || !AXIsProcessTrusted()) return -1;
    AXUIElementRef appEl = AXUIElementCreateApplication(pid);
    if (appEl == NULL) return -1;
    AXUIElementSetMessagingTimeout(appEl, 0.5f);
    if (!GhostDeskIsGhostDeskViewer(appEl)) {
        CFRelease(appEl);
        return 0;
    }
    int result = 0;
    BOOL found = NO;
    CFTypeRef menuBarValue = NULL;
    if (AXUIElementCopyAttributeValue(appEl, kAXMenuBarAttribute, &menuBarValue) != kAXErrorSuccess || menuBarValue == NULL) {
        CFRelease(appEl);
        return 0;
    }
    CFTypeRef barChildrenValue = NULL;
    if (AXUIElementCopyAttributeValue((AXUIElementRef)menuBarValue, kAXChildrenAttribute, &barChildrenValue) == kAXErrorSuccess && barChildrenValue != NULL) {
        NSArray *barItems = (__bridge NSArray *)barChildrenValue;
        // First check the View menu; then scan every menu bar menu in case
        // the app's menu layout differs. The item title is matched in English.
        for (int pass = 0; pass < 2 && !found; pass++) {
            for (id barItemObj in barItems) {
                AXUIElementRef barItem = (__bridge AXUIElementRef)barItemObj;
                NSString *barTitle = nil;
                CFTypeRef barTitleValue = NULL;
                if (AXUIElementCopyAttributeValue(barItem, kAXTitleAttribute, &barTitleValue) == kAXErrorSuccess && barTitleValue != NULL) {
                    if (CFGetTypeID(barTitleValue) == CFStringGetTypeID()) {
                        barTitle = (__bridge NSString *)barTitleValue;
                    }
                }
                BOOL isView = (barTitle != nil && [barTitle caseInsensitiveCompare:@"View"] == NSOrderedSame);
                if (barTitleValue != NULL) CFRelease(barTitleValue);
                if (pass == 0 && !isView) continue;
                CFTypeRef menusValue = NULL;
                if (AXUIElementCopyAttributeValue(barItem, kAXChildrenAttribute, &menusValue) != kAXErrorSuccess || menusValue == NULL) continue;
                NSArray *menus = (__bridge NSArray *)menusValue;
                for (id menuObj in menus) {
                    AXUIElementRef menuEl = (__bridge AXUIElementRef)menuObj;
                    CFTypeRef itemsValue = NULL;
                    if (AXUIElementCopyAttributeValue(menuEl, kAXChildrenAttribute, &itemsValue) != kAXErrorSuccess || itemsValue == NULL) continue;
                    NSArray *menuItems = (__bridge NSArray *)itemsValue;
                    for (id itemObj in menuItems) {
                        AXUIElementRef item = (__bridge AXUIElementRef)itemObj;
                        CFTypeRef titleValue = NULL;
                        AXError titleErr = AXUIElementCopyAttributeValue(item, kAXTitleAttribute, &titleValue);
                        if (titleErr != kAXErrorSuccess || titleValue == NULL) {
                            if (titleValue != NULL) CFRelease(titleValue);
                            continue;
                        }
                        BOOL isAdaptive = NO;
                        if (CFGetTypeID(titleValue) == CFStringGetTypeID()) {
                            NSString *title = [(__bridge NSString *)titleValue lowercaseString];
                            isAdaptive = [title hasPrefix:@"adaptive quality"];
                        }
                        CFRelease(titleValue);
                        if (!isAdaptive) continue;
                        found = YES;
                        if (GhostDeskAXItemMarked(item)) {
                            result = 1;
                        } else if (GhostDeskAXItemEnabled(item)) {
                            if (AXUIElementPerformAction(item, kAXPressAction) == kAXErrorSuccess) {
                                result = 1;
                            }
                        }
                        break;
                    }
                    CFRelease(itemsValue);
                    if (found) break;
                }
                CFRelease(menusValue);
                if (found) break;
            }
        }
        CFRelease(barChildrenValue);
    }
    CFRelease(menuBarValue);
    CFRelease(appEl);
    return result;
}

static void GhostDeskEnsureAdaptiveQuality(pid_t pid, BOOL visible) {
    if (pid <= 0 || gQualityInFlight || !AXIsProcessTrusted()) return;
    NSTimeInterval now = [[NSProcessInfo processInfo] systemUptime];
    GhostDeskQualitySlot *slot = NULL;
    GhostDeskQualitySlot *freeSlot = NULL;
    for (int i = 0; i < kGhostDeskMaxQualitySlots; i++) {
        if (gQualitySlots[i].pid == pid) {
            slot = &gQualitySlots[i];
            break;
        }
        if (freeSlot == NULL && gQualitySlots[i].pid == 0) freeSlot = &gQualitySlots[i];
    }
    if (slot == NULL) {
        if (freeSlot == NULL) {
            for (int i = 0; i < kGhostDeskMaxQualitySlots; i++) {
                if (gQualitySlots[i].done) {
                    freeSlot = &gQualitySlots[i];
                    break;
                }
            }
        }
        if (freeSlot == NULL) freeSlot = &gQualitySlots[0];
        memset(freeSlot, 0, sizeof(*freeSlot));
        freeSlot->pid = pid;
        freeSlot->visible = visible;
        freeSlot->nextAttempt = now + 0.5;
        slot = freeSlot;
    } else if (visible && !slot->visible && !slot->done) {
        // Viewer was hidden and is visible again: try again right away.
        slot->attempts = 0;
        slot->nextAttempt = now + 0.5;
        slot->visible = YES;
    } else {
        slot->visible = visible;
    }
    if (slot->done || now < slot->nextAttempt) return;
    if (slot->attempts >= 200) {
        slot->done = YES;
        return;
    }
    slot->attempts++;
    // Retry quickly while the window connects, then slowly. Hidden viewers try
    // once a minute after the first minute so a later F9 show retries at once.
    NSTimeInterval delay = (slot->attempts <= 15) ? 1.0 : 3.0;
    if (!visible && slot->attempts > 40) delay = 60.0;
    slot->nextAttempt = now + delay;
    gQualityInFlight = YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            int r = GhostDeskApplyAdaptiveQuality(pid);
            dispatch_async(dispatch_get_main_queue(), ^{
                gQualityInFlight = NO;
                for (int i = 0; i < kGhostDeskMaxQualitySlots; i++) {
                    if (gQualitySlots[i].pid != pid) continue;
                    if (r == 1) {
                        gQualitySlots[i].done = YES;
                        NSLog(@"GhostDesk F9: Adaptive Quality active in Screen Sharing (pid %d).", (int)pid);
                    }
                    break;
                }
            });
        }
    });
}

static void GhostDeskAddChromeRect(GhostDeskChromeInfo *info, CGRect rect) {
    if (info == NULL || info->count >= 8) return;
    if (rect.size.width <= 0 || rect.size.height <= 0) return;
    info->rects[info->count++] = rect;
}

static BOOL GhostDeskFindToolbarFrame(AXUIElementRef element, int depth, int *budget, CGRect *outFrame) {
    if (element == NULL || depth < 0 || budget == NULL || *budget <= 0) return NO;
    (*budget)--;
    CFTypeRef roleValue = NULL;
    if (AXUIElementCopyAttributeValue(element, kAXRoleAttribute, &roleValue) == kAXErrorSuccess && roleValue != NULL) {
        NSString *role = (__bridge NSString *)roleValue;
        BOOL isToolbar = [role isEqualToString:@"AXToolbar"];
        CFRelease(roleValue);
        if (isToolbar && GhostDeskGetAXFrame(element, outFrame)) return YES;
    }
    if (depth == 0) return NO;
    CFTypeRef childrenValue = NULL;
    if (AXUIElementCopyAttributeValue(element, kAXChildrenAttribute, &childrenValue) == kAXErrorSuccess && childrenValue != NULL) {
        NSArray *children = (__bridge NSArray *)childrenValue;
        NSUInteger count = children.count;
        if (count > 80) count = 80;
        for (NSUInteger i = 0; i < count; i++) {
            AXUIElementRef child = (__bridge AXUIElementRef)children[i];
            if (GhostDeskFindToolbarFrame(child, depth - 1, budget, outFrame)) {
                CFRelease(childrenValue);
                return YES;
            }
        }
        CFRelease(childrenValue);
    }
    return NO;
}

// Runs on a background queue: AX messaging can block when Screen Sharing is
// busy, and blocking the main run loop would stall the event tap and freeze
// the disassociated cursor.
static GhostDeskChromeInfo GhostDeskCollectChromeInfo(pid_t pid, CGRect windowBounds, BOOL coversDisplay) {
    GhostDeskChromeInfo info;
    memset(&info, 0, sizeof(info));
    info.fullScreen = coversDisplay;
    info.contentTop = windowBounds.origin.y;
    if (!info.fullScreen) {
        info.contentTop = windowBounds.origin.y + 28.0;
        if (info.contentTop > CGRectGetMaxY(windowBounds)) info.contentTop = CGRectGetMaxY(windowBounds);
        GhostDeskAddChromeRect(&info, CGRectMake(windowBounds.origin.x, windowBounds.origin.y, windowBounds.size.width, 28.0));
    }
    if (!GhostDeskAccessibilityTrusted(NO)) return info;
    AXUIElementRef appElement = AXUIElementCreateApplication(pid);
    if (appElement == NULL) return info;
    AXUIElementSetMessagingTimeout(appElement, 0.25f);
    CFTypeRef windowsValue = NULL;
    if (AXUIElementCopyAttributeValue(appElement, kAXWindowsAttribute, &windowsValue) == kAXErrorSuccess && windowsValue != NULL) {
        NSArray *windows = (__bridge NSArray *)windowsValue;
        AXUIElementRef bestWindow = NULL;
        CGFloat bestScore = CGFLOAT_MAX;
        for (id item in windows) {
            AXUIElementRef win = (__bridge AXUIElementRef)item;
            CGRect frame = CGRectZero;
            if (!GhostDeskGetAXFrame(win, &frame)) continue;
            CGFloat score = fabs(frame.origin.x - windowBounds.origin.x) +
                            fabs(frame.origin.y - windowBounds.origin.y) +
                            fabs(frame.size.width - windowBounds.size.width) +
                            fabs(frame.size.height - windowBounds.size.height);
            if (score < bestScore) {
                bestScore = score;
                bestWindow = win;
            }
        }
        if (bestWindow != NULL) {
            CFTypeRef fullScreenValue = NULL;
            if (AXUIElementCopyAttributeValue(bestWindow, CFSTR("AXFullScreen"), &fullScreenValue) == kAXErrorSuccess && fullScreenValue != NULL) {
                if (CFGetTypeID(fullScreenValue) == CFBooleanGetTypeID() && CFBooleanGetValue((CFBooleanRef)fullScreenValue)) {
                    info.fullScreen = YES;
                    info.contentTop = windowBounds.origin.y;
                    info.count = 0;
                }
                CFRelease(fullScreenValue);
            }
            if (!info.fullScreen) {
                CFStringRef buttonAttrs[] = {
                    kAXCloseButtonAttribute,
                    kAXMinimizeButtonAttribute,
                    kAXZoomButtonAttribute,
                    CFSTR("AXFullScreenButton")
                };
                for (int i = 0; i < 4; i++) {
                    CFTypeRef buttonValue = NULL;
                    if (AXUIElementCopyAttributeValue(bestWindow, buttonAttrs[i], &buttonValue) == kAXErrorSuccess && buttonValue != NULL) {
                        CGRect buttonFrame = CGRectZero;
                        if (GhostDeskGetAXFrame((AXUIElementRef)buttonValue, &buttonFrame)) {
                            GhostDeskAddChromeRect(&info, CGRectInset(buttonFrame, -4, -4));
                        }
                        CFRelease(buttonValue);
                    }
                }
                CGRect toolbarFrame = CGRectZero;
                int budget = 120;
                if (GhostDeskFindToolbarFrame(bestWindow, 3, &budget, &toolbarFrame)) {
                    GhostDeskAddChromeRect(&info, toolbarFrame);
                    CGFloat toolbarBottom = CGRectGetMaxY(toolbarFrame);
                    if (toolbarBottom > info.contentTop) info.contentTop = toolbarBottom;
                    if (info.contentTop > CGRectGetMaxY(windowBounds)) info.contentTop = CGRectGetMaxY(windowBounds);
                }
            }
        }
        CFRelease(windowsValue);
    }
    CFRelease(appElement);
    return info;
}

static void GhostDeskApplyLock(BOOL locked, CGRect lockRect, BOOL fullScreen) {
    BOOL changed = (gLocked != locked);
    gLocked = locked;
    BOOL tapReady = NO;
    if (locked) {
        gLockRect = lockRect;
        gHasLockRect = !CGRectIsEmpty(lockRect);
        gViewerFullScreen = fullScreen;
        if (gHasLockRect) {
            tapReady = GhostDeskEnsureEventTap();
            if (tapReady) {
                GhostDeskDisableWarpSuppression();
                GhostDeskDisassociateMouse();
                if (!gHasSynthLocation) {
                    gSynthLocation = GhostDeskClampPoint(GhostDeskCurrentCursorLocation(), gLockRect);
                    gHasSynthLocation = YES;
                } else {
                    gSynthLocation = GhostDeskClampPoint(gSynthLocation, gLockRect);
                }
                GhostDeskWarpCursorTo(&gSynthLocation, NULL);
            } else {
                // Without a tap we cannot confine the cursor; make sure the
                // mouse is not left disassociated and frozen.
                GhostDeskAssociateMouse();
                gHasSynthLocation = NO;
                gWarpRecordCount = 0;
            }
        }
    } else {
        gHasLockRect = NO;
        gChromeRectCount = 0;
        gViewerFullScreen = NO;
        gHasSynthLocation = NO;
        gWarpRecordCount = 0;
        GhostDeskRemoveEventTap();
    }
    if (changed) {
        if (locked) {
            NSLog(@"GhostDesk F9: viewer lock %@", tapReady ? @"ON (cursor confined)" : @"PENDING (grant Accessibility to ghostdesk-hotkey)");
        } else {
            NSLog(@"GhostDesk F9: viewer lock OFF");
        }
    }
}

static void GhostDeskUpdateLock(void) {
    if (gHidingViewer) return;
    NSArray<NSRunningApplication *> *apps = GhostDeskScreenSharingApps();
    for (NSRunningApplication *app in apps) {
        GhostDeskEnsureAdaptiveQuality(app.processIdentifier, !app.hidden);
    }
    BOOL anyVisible = NO;
    for (NSRunningApplication *app in apps) {
        if (!app.hidden) {
            anyVisible = YES;
            break;
        }
    }
    if (!anyVisible) {
        gLastViewerBounds = CGRectZero;
        GhostDeskApplyLock(NO, CGRectZero, NO);
        return;
    }

    CGRect bounds = CGRectZero;
    pid_t pid = 0;
    if (!GhostDeskFindViewerWindow(&bounds, &pid)) {
        gLastViewerBounds = CGRectZero;
        GhostDeskApplyLock(NO, CGRectZero, NO);
        return;
    }

    // Keep the viewer in front before locking so clicks inside the lock rect
    // reach it, and while the lock is active so another window cannot cover
    // it. Do not steal focus while Accessibility is still missing, so the
    // user can grant it in System Settings.
    if (gEventTap != NULL || AXIsProcessTrusted()) {
        NSRunningApplication *front = NSWorkspace.sharedWorkspace.frontmostApplication;
        if (front != nil && !GhostDeskIsScreenSharing(front)) {
            GhostDeskActivateViewer();
        }
    }

    CGPoint center = CGPointMake(CGRectGetMidX(bounds), CGRectGetMidY(bounds));
    CGDirectDisplayID display = GhostDeskDisplayForPoint(center);
    CGRect screen = CGDisplayBounds(display);
    BOOL boundsFullScreen = NO;
    if (!CGRectIsEmpty(screen)) {
        const CGFloat tolerance = 2.0;
        if (fabs(bounds.origin.x - screen.origin.x) <= tolerance &&
            fabs(bounds.origin.y - screen.origin.y) <= tolerance &&
            fabs(bounds.size.width - screen.size.width) <= tolerance &&
            fabs(bounds.size.height - screen.size.height) <= tolerance) {
            boundsFullScreen = YES;
        }
    }

    BOOL boundsChanged = !CGRectEqualToRect(bounds, gLastViewerBounds);
    if (boundsChanged) {
        gLastViewerBounds = bounds;
        gChromeNeedsRefresh = YES;
        // Fallback chrome while the AX query runs in the background. The title
        // bar is blocked immediately so the viewer cannot be dragged.
        gChromeRectCount = 0;
        gViewerFullScreen = boundsFullScreen;
        gContentTop = boundsFullScreen ? bounds.origin.y : bounds.origin.y + 28.0;
        if (gContentTop > CGRectGetMaxY(bounds)) gContentTop = CGRectGetMaxY(bounds);
        if (!boundsFullScreen && gChromeRectCount < 8) {
            gChromeRects[gChromeRectCount++] = CGRectMake(bounds.origin.x, bounds.origin.y, bounds.size.width, 28.0);
        }
    }
    if (gChromeNeedsRefresh && !gAXCollectInProgress) {
        gChromeNeedsRefresh = NO;
        gAXCollectInProgress = YES;
        pid_t collectPID = pid;
        CGRect collectBounds = bounds;
        BOOL collectCovers = boundsFullScreen;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
            @autoreleasepool {
                GhostDeskChromeInfo info = GhostDeskCollectChromeInfo(collectPID, collectBounds, collectCovers);
                dispatch_async(dispatch_get_main_queue(), ^{
                    gAXCollectInProgress = NO;
                    if (gHidingViewer || !CGRectEqualToRect(collectBounds, gLastViewerBounds)) {
                        gChromeNeedsRefresh = YES;
                        return;
                    }
                    gChromeRectCount = info.count;
                    for (int i = 0; i < info.count; i++) {
                        gChromeRects[i] = info.rects[i];
                    }
                    gContentTop = info.contentTop;
                    gViewerFullScreen = info.fullScreen;
                    GhostDeskUpdateLock();
                });
            }
        });
    }

    CGRect lock = bounds;
    if (!gViewerFullScreen) {
        CGFloat top = gContentTop;
        if (top < bounds.origin.y) top = bounds.origin.y;
        if (top > CGRectGetMaxY(bounds)) top = CGRectGetMaxY(bounds);
        if (top > lock.origin.y) {
            lock.size.height = CGRectGetMaxY(lock) - top;
            lock.origin.y = top;
        }
    }
    if (!CGRectIsEmpty(screen)) {
        CGRect safe = CGRectInset(screen, 2.0, 2.0);
        lock = CGRectIntersection(lock, safe);
    }
    if (CGRectIsNull(lock) || CGRectIsEmpty(lock)) {
        gLastViewerBounds = CGRectZero;
        GhostDeskApplyLock(NO, CGRectZero, NO);
        return;
    }
    lock = CGRectInset(lock, 1.0, 1.0);
    if (lock.size.width < 50 || lock.size.height < 50) {
        gLastViewerBounds = CGRectZero;
        GhostDeskApplyLock(NO, CGRectZero, NO);
        return;
    }

    GhostDeskApplyLock(YES, lock, gViewerFullScreen);
}

static void GhostDeskToggleViewer(void) {
    NSTimeInterval now = [[NSProcessInfo processInfo] systemUptime];
    if (gHasToggled && (now - gLastToggleTime) < 0.3) return;
    gHasToggled = YES;
    gLastToggleTime = now;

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
        // Free the mouse immediately, then remove the event tap after this
        // callback returns.
        gHidingViewer = YES;
        gLocked = NO;
        gHasLockRect = NO;
        gHasSynthLocation = NO;
        gWarpRecordCount = 0;
        GhostDeskAssociateMouse();
        NSLog(@"GhostDesk F9: viewer lock OFF");
        dispatch_async(dispatch_get_main_queue(), ^{
            GhostDeskRemoveEventTap();
            gChromeRectCount = 0;
            gViewerFullScreen = NO;
            gHidingViewer = NO;
        });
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
        BOOL checkOnly = NO;
        for (int i = 1; i < argc; i++) {
            if (strcmp(argv[i], "--cli") == 0 && i + 1 < argc) {
                gCLIPath = [NSString stringWithUTF8String:argv[++i]];
            } else if (strcmp(argv[i], "--toggle") == 0) {
                runOnce = YES;
            } else if (strcmp(argv[i], "--check") == 0) {
                checkOnly = YES;
            }
        }
        if (checkOnly) {
            BOOL trusted = AXIsProcessTrusted();
            printf("accessibility=%s\n", trusted ? "yes" : "no");
            return trusted ? 0 : 2;
        }
        atexit(GhostDeskCleanupMouse);
        signal(SIGTERM, GhostDeskSignalHandler);
        signal(SIGINT, GhostDeskSignalHandler);
        signal(SIGHUP, GhostDeskSignalHandler);
        // Clear any stale disassociation left by a previous crash or restart.
        CGAssociateMouseAndMouseCursorPosition(true);
        GhostDeskDisableWarpSuppression();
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
        gLockTimer = [NSTimer timerWithTimeInterval:0.25 repeats:YES block:^(NSTimer *timer) {
            (void)timer;
            GhostDeskUpdateLock();
        }];
        [[NSRunLoop mainRunLoop] addTimer:gLockTimer forMode:NSRunLoopCommonModes];
        GhostDeskUpdateLock();
        NSLog(@"GhostDesk F9: viewer toggle and lock ready.");
        [app run];
    }
    return 0;
}
