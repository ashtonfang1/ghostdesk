// GhostDesk F9 viewer toggle and lock helper.
// Runs as the host user from ~/Library/LaunchAgents/com.ghostdesk.hotkey.plist.
// Press F9 to hide the Screen Sharing viewer; press F9 again to show it.
// While the viewer is visible, the cursor is locked inside the viewer window:
// clicks outside it (the underlay), hide/close/minimize/quit/space-switch
// shortcuts and trackpad Space/Mission Control swipes are blocked. Only F9
// hides or shows the viewer. F7/F8 and other keys pass through to the monitor.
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

static EventHotKeyRef gHotKeyRef = NULL;
static NSString *gCLIPath = @"/Users/Shared/ghostdesk/bin/ghostdesk";
static BOOL gOpeningViewer = NO;

static CFMachPortRef gEventTap = NULL;
static CFRunLoopSourceRef gEventTapSource = NULL;
static BOOL gLocked = NO;
static BOOL gHasLockRect = NO;
static CGRect gLockRect = CGRectZero;
static CGRect gChromeRects[8];
static int gChromeRectCount = 0;
static BOOL gViewerFullScreen = NO;
static NSTimer *gLockTimer = nil;
static BOOL gAccessibilityPrompted = NO;
static CGRect gLastViewerBounds = CGRectZero;
static int gLockTick = 0;
static BOOL gHidingViewer = NO;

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

static CGEventRef GhostDeskEventTapCallback(CGEventTapProxy proxy, CGEventType type, CGEventRef event, void *userData) {
    (void)proxy;
    (void)userData;
    if (type == kCGEventTapDisabledByTimeout || type == kCGEventTapDisabledByUserInput) {
        if (!AXIsProcessTrusted()) {
            // Accessibility was revoked. Re-enabling an untrusted active tap can
            // stall the WindowServer, so unlock and remove it instead.
            gLocked = NO;
            gHasLockRect = NO;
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

    if (type == kCGEventFlagsChanged) {
        return event;
    }

    CGPoint loc = CGEventGetLocation(event);
    if (type == kCGEventMouseMoved || type == kCGEventLeftMouseDragged ||
        type == kCGEventRightMouseDragged || type == kCGEventOtherMouseDragged) {
        if (!gHasLockRect) return event;
        CGPoint clamped = GhostDeskClampPoint(loc, gLockRect);
        if (!CGPointEqualToPoint(clamped, loc)) {
            CGEventSetLocation(event, clamped);
            CGWarpMouseCursorPosition(clamped);
        }
        return event;
    }

    if (type == kCGEventLeftMouseDown || type == kCGEventLeftMouseUp ||
        type == kCGEventRightMouseDown || type == kCGEventRightMouseUp ||
        type == kCGEventOtherMouseDown || type == kCGEventOtherMouseUp ||
        type == kCGEventScrollWheel) {
        if (!gHasLockRect) return event;
        if (!CGRectContainsPoint(gLockRect, loc)) {
            return NULL;
        }
        if (GhostDeskIsChromePoint(loc)) {
            return NULL;
        }
        return event;
    }

    return event;
}

static BOOL GhostDeskEnsureEventTap(void) {
    if (gEventTap != NULL) {
        if (!CGEventTapIsEnabled(gEventTap)) {
            CGEventTapEnable(gEventTap, true);
        }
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
    mask |= CGEventMaskBit(kCGEventKeyDown);
    mask |= CGEventMaskBit(kCGEventKeyUp);
    mask |= CGEventMaskBit(kCGEventFlagsChanged);
    mask |= (1ULL << 29); // kCGSEventGesture
    mask |= (1ULL << 30); // kCGSEventDockControl
    mask |= (1ULL << 31); // kCGSEventFluidTouchGesture

    gEventTap = CGEventTapCreate(kCGSessionEventTap, kCGHeadInsertEventTap,
                                 kCGEventTapOptionDefault, mask,
                                 GhostDeskEventTapCallback, NULL);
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
    NSLog(@"GhostDesk F9: viewer lock event tap installed.");
    return YES;
}

static void GhostDeskRemoveEventTap(void) {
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
        CGFloat area = bounds.size.width * bounds.size.height;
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

static void GhostDeskAddChromeRect(CGRect rect) {
    if (gChromeRectCount >= 8) return;
    if (rect.size.width <= 0 || rect.size.height <= 0) return;
    gChromeRects[gChromeRectCount++] = rect;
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

static void GhostDeskCollectChromeRects(pid_t pid, CGRect windowBounds) {
    gChromeRectCount = 0;
    gViewerFullScreen = NO;
    if (!GhostDeskAccessibilityTrusted(NO)) return;
    AXUIElementRef appElement = AXUIElementCreateApplication(pid);
    if (appElement == NULL) return;
    AXUIElementSetMessagingTimeout(appElement, 0.5f);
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
                if (CFGetTypeID(fullScreenValue) == CFBooleanGetTypeID()) {
                    gViewerFullScreen = CFBooleanGetValue((CFBooleanRef)fullScreenValue);
                }
                CFRelease(fullScreenValue);
            }
            if (!gViewerFullScreen) {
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
                            GhostDeskAddChromeRect(CGRectInset(buttonFrame, -4, -4));
                        }
                        CFRelease(buttonValue);
                    }
                }
                CGRect toolbarFrame = CGRectZero;
                int budget = 120;
                if (GhostDeskFindToolbarFrame(bestWindow, 3, &budget, &toolbarFrame)) {
                    GhostDeskAddChromeRect(toolbarFrame);
                }
            }
        }
        CFRelease(windowsValue);
    }
    CFRelease(appElement);
}

static void GhostDeskApplyLock(BOOL locked, CGRect lockRect, const CGRect *chromeRects, int chromeCount, BOOL fullScreen) {
    BOOL changed = (gLocked != locked);
    gLocked = locked;
    BOOL tapReady = NO;
    if (locked) {
        gLockRect = lockRect;
        gHasLockRect = !CGRectIsEmpty(lockRect);
        gViewerFullScreen = fullScreen;
        gChromeRectCount = chromeCount > 8 ? 8 : chromeCount;
        for (int i = 0; i < gChromeRectCount; i++) {
            gChromeRects[i] = chromeRects[i];
        }
        tapReady = GhostDeskEnsureEventTap();
    } else {
        gHasLockRect = NO;
        gChromeRectCount = 0;
        gViewerFullScreen = NO;
        GhostDeskRemoveEventTap();
    }
    if (changed) {
        if (locked) {
            NSLog(@"GhostDesk F9: viewer lock %@", tapReady ? @"ON" : @"PENDING (grant Accessibility to ghostdesk-hotkey)");
        } else {
            NSLog(@"GhostDesk F9: viewer lock OFF");
        }
    }
}

static void GhostDeskUpdateLock(void) {
    if (gHidingViewer) return;
    NSArray<NSRunningApplication *> *apps = GhostDeskScreenSharingApps();
    BOOL anyVisible = NO;
    for (NSRunningApplication *app in apps) {
        if (!app.hidden) {
            anyVisible = YES;
            break;
        }
    }
    if (!anyVisible) {
        gLastViewerBounds = CGRectZero;
        GhostDeskApplyLock(NO, CGRectZero, NULL, 0, NO);
        return;
    }

    CGRect bounds = CGRectZero;
    pid_t pid = 0;
    if (!GhostDeskFindViewerWindow(&bounds, &pid)) {
        gLastViewerBounds = CGRectZero;
        GhostDeskApplyLock(NO, CGRectZero, NULL, 0, NO);
        return;
    }

    // Keep the viewer in front while it is locked so another window cannot sit
    // over it and receive clicks inside the lock rectangle.
    NSRunningApplication *front = NSWorkspace.sharedWorkspace.frontmostApplication;
    if (front != nil && !GhostDeskIsScreenSharing(front)) {
        GhostDeskActivateViewer();
    }

    CGRect lock = bounds;
    CGPoint center = CGPointMake(CGRectGetMidX(bounds), CGRectGetMidY(bounds));
    CGDirectDisplayID display = CGMainDisplayID();
    CGDirectDisplayID foundDisplay = 0;
    uint32_t displayCount = 0;
    if (CGGetDisplaysWithPoint(center, 1, &foundDisplay, &displayCount) == kCGErrorSuccess && displayCount > 0) {
        display = foundDisplay;
    }
    CGRect screen = CGDisplayBounds(display);
    if (!CGRectIsEmpty(screen)) {
        CGRect safe = CGRectInset(screen, 2.0, 2.0);
        lock = CGRectIntersection(lock, safe);
    }
    lock = CGRectInset(lock, 1.0, 1.0);
    if (lock.size.width < 50 || lock.size.height < 50) {
        gLastViewerBounds = CGRectZero;
        GhostDeskApplyLock(NO, CGRectZero, NULL, 0, NO);
        return;
    }

    gLockTick++;
    BOOL boundsChanged = !CGRectEqualToRect(bounds, gLastViewerBounds);
    if (boundsChanged || (gLockTick % 4) == 0) {
        gLastViewerBounds = bounds;
        GhostDeskCollectChromeRects(pid, bounds);
        if (!gViewerFullScreen) {
            GhostDeskAddChromeRect(CGRectMake(bounds.origin.x, bounds.origin.y, bounds.size.width, 28.0));
        }
    }
    GhostDeskApplyLock(YES, lock, gChromeRects, gChromeRectCount, gViewerFullScreen);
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
        // Unlock immediately, then remove the event tap after this callback returns.
        gHidingViewer = YES;
        gLocked = NO;
        gHasLockRect = NO;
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
