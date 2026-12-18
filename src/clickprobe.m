// GhostDesk click probe (clickprobe.m).
// Opens a full-screen target window in the current Aqua session, sends synthetic
// clicks at known screen coordinates through gclick (or itself), and checks that
// the clicks arrive at the exact pixels. App-agnostic: no target app is needed.
//
// Usage:
//   ghostdesk-clickprobe --gclick /path/to/gclick --targets "0,0;960,540" \
//                        --timeout 8 --result /tmp/clickprobe.json
//   ghostdesk-clickprobe --self-test --targets "0,0;960,540"
//
// Coordinates are top-left origin screen pixels. A pass requires the main
// display to be at (0, 0), and every click to land within 2 px of its target.

#import <Cocoa/Cocoa.h>
#import <ApplicationServices/ApplicationServices.h>
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

@class GDProbeController;

@interface GDProbeWindow : NSWindow
@end
@implementation GDProbeWindow
- (BOOL)canBecomeKeyWindow { return YES; }
- (BOOL)canBecomeMainWindow { return YES; }
@end

@interface GDProbeView : NSView
@property (nonatomic, weak) GDProbeController *controller;
@end

@interface GDProbeController : NSObject <NSApplicationDelegate>
@property (nonatomic, strong) GDProbeWindow *window;
@property (nonatomic, strong) GDProbeView *view;
@property (nonatomic, strong) NSMutableArray<NSDictionary *> *targets;
@property (nonatomic, strong) NSMutableArray<NSDictionary *> *clicks;
@property (nonatomic, strong) NSMutableSet<NSNumber *> *hitTargets;
@property (nonatomic, copy) NSString *resultPath;
@property (nonatomic, copy) NSString *gclickPath;
@property (nonatomic, assign) BOOL selfTest;
@property (nonatomic, assign) BOOL finished;
@property (nonatomic, assign) double tolerance;
@property (nonatomic, assign) double timeout;
@property (nonatomic, assign) CGDirectDisplayID displayID;
@property (nonatomic, assign) CGRect displayBounds;
@end

static BOOL GDParseDouble(NSString *text, double *out) {
    if (text.length == 0) return NO;
    const char *c = text.UTF8String;
    char *end = NULL;
    double value = strtod(c, &end);
    if (end == c) return NO;
    while (*end == ' ' || *end == '\t') end++;
    if (*end != '\0' || !isfinite(value)) return NO;
    *out = value;
    return YES;
}

@implementation GDProbeView

- (BOOL)acceptsFirstResponder { return YES; }
- (BOOL)acceptsFirstMouse:(NSEvent *)event { return YES; }
- (BOOL)isOpaque { return YES; }

- (void)drawRect:(NSRect)dirtyRect {
    (void)dirtyRect;
    GDProbeController *controller = self.controller;
    CGFloat w = self.bounds.size.width;
    CGFloat h = self.bounds.size.height;

    [[NSColor colorWithCalibratedRed:0.055 green:0.070 blue:0.115 alpha:1.0] setFill];
    NSRectFill(self.bounds);

    NSDictionary *titleAttrs = @{
        NSFontAttributeName: [NSFont systemFontOfSize:30 weight:NSFontWeightSemibold],
        NSForegroundColorAttributeName: [NSColor whiteColor],
    };
    NSString *title = @"GhostDesk click probe";
    NSSize titleSize = [title sizeWithAttributes:titleAttrs];
    [title drawAtPoint:NSMakePoint((w - titleSize.width) / 2.0, h - 86.0) withAttributes:titleAttrs];

    NSDictionary *hintAttrs = @{
        NSFontAttributeName: [NSFont systemFontOfSize:18 weight:NSFontWeightRegular],
        NSForegroundColorAttributeName: [NSColor colorWithCalibratedWhite:0.75 alpha:1.0],
    };
    NSString *hint = @"Synthetic clicks are landing on this window for a few seconds.";
    NSSize hintSize = [hint sizeWithAttributes:hintAttrs];
    [hint drawAtPoint:NSMakePoint((w - hintSize.width) / 2.0, h - 126.0) withAttributes:hintAttrs];

    NSDictionary *labelAttrs = @{
        NSFontAttributeName: [NSFont monospacedSystemFontOfSize:22 weight:NSFontWeightMedium],
        NSForegroundColorAttributeName: [NSColor whiteColor],
    };

    NSUInteger index = 0;
    for (NSDictionary *target in controller.targets) {
        double tx = [target[@"x"] doubleValue];
        double ty = [target[@"y"] doubleValue];
        CGFloat x = (CGFloat)tx;
        CGFloat y = h - (CGFloat)ty;
        BOOL hit = [controller.hitTargets containsObject:@(index)];

        NSColor *ring = hit ? [NSColor colorWithCalibratedRed:0.37 green:0.89 blue:0.63 alpha:1.0]
                            : [NSColor colorWithCalibratedRed:0.54 green:0.64 blue:1.0 alpha:1.0];
        [ring setStroke];
        NSBezierPath *circle = [NSBezierPath bezierPathWithOvalInRect:NSMakeRect(x - 22.0, y - 22.0, 44.0, 44.0)];
        circle.lineWidth = 4.0;
        [circle stroke];
        NSBezierPath *cross = [NSBezierPath bezierPath];
        [cross moveToPoint:NSMakePoint(x - 34.0, y)];
        [cross lineToPoint:NSMakePoint(x + 34.0, y)];
        [cross moveToPoint:NSMakePoint(x, y - 34.0)];
        [cross lineToPoint:NSMakePoint(x, y + 34.0)];
        cross.lineWidth = 2.0;
        [cross stroke];

        NSString *label = [NSString stringWithFormat:@"(%ld, %ld)", (long)llround(tx), (long)llround(ty)];
        NSSize labelSize = [label sizeWithAttributes:labelAttrs];
        CGFloat lx = x + 34.0;
        CGFloat ly = y + 24.0;
        if (lx + labelSize.width > w - 20.0) lx = x - 34.0 - labelSize.width;
        if (ly + labelSize.height > h - 20.0) ly = y - 34.0 - labelSize.height;
        if (lx < 20.0) lx = 20.0;
        if (ly < 20.0) ly = 20.0;
        [label drawAtPoint:NSMakePoint(lx, ly) withAttributes:labelAttrs];
        index++;
    }
}

- (void)mouseDown:(NSEvent *)event {
    [self.controller receiveMouseDown:event inView:self];
}

@end

@implementation GDProbeController

- (instancetype)init {
    self = [super init];
    if (self) {
        _targets = [NSMutableArray array];
        _clicks = [NSMutableArray array];
        _hitTargets = [NSMutableSet set];
        _tolerance = 2.0;
        _timeout = 8.0;
        _finished = NO;
    }
    return self;
}

- (NSDictionary *)screenInfo {
    NSScreen *screen = [NSScreen screens].firstObject;
    CGRect bounds = CGDisplayBounds(self.displayID);
    size_t pw = CGDisplayPixelsWide(self.displayID);
    size_t ph = CGDisplayPixelsHigh(self.displayID);
    double refresh = 0.0;
    CGDisplayModeRef mode = CGDisplayCopyDisplayMode(self.displayID);
    if (mode) {
        refresh = CGDisplayModeGetRefreshRate(mode);
        CGDisplayModeRelease(mode);
    }
    double scale = bounds.size.width > 0.0 ? (double)pw / bounds.size.width : 0.0;
    return @{
        @"display_id": @(self.displayID),
        @"main": @(CGDisplayIsMain(self.displayID)),
        @"origin_x": @(llround(bounds.origin.x)),
        @"origin_y": @(llround(bounds.origin.y)),
        @"width": @(llround(bounds.size.width)),
        @"height": @(llround(bounds.size.height)),
        @"pixel_width": @(pw),
        @"pixel_height": @(ph),
        @"refresh_hz": @(round(refresh * 10.0) / 10.0),
        @"scale": @(round(scale * 100.0) / 100.0),
        @"appkit_frame_x": screen ? @(llround(screen.frame.origin.x)) : @(0),
        @"appkit_frame_y": screen ? @(llround(screen.frame.origin.y)) : @(0),
    };
}

- (NSDictionary *)reportWithPass:(BOOL)pass message:(NSString *)message {
    return @{
        @"tool": @"ghostdesk-clickprobe",
        @"pass": @(pass),
        @"message": message ?: @"",
        @"screen": [self screenInfo],
        @"tolerance_px": @(self.tolerance),
        @"targets": self.targets,
        @"clicks": self.clicks,
    };
}

- (void)finishWithPass:(BOOL)pass message:(NSString *)message {
    if (self.finished) return;
    self.finished = YES;

    NSDictionary *report = [self reportWithPass:pass message:message];
    NSError *error = nil;
    NSData *data = [NSJSONSerialization dataWithJSONObject:report options:0 error:&error];
    if (data) {
        if (self.resultPath.length > 0) {
            [data writeToFile:self.resultPath atomically:YES];
        }
        fwrite(data.bytes, 1, data.length, stdout);
        fputc('\n', stdout);
        fflush(stdout);
    } else {
        fprintf(stderr, "clickprobe: could not encode result JSON\n");
    }
    [self.window orderOut:nil];
    exit(pass ? 0 : 1);
}

- (void)timeoutFired:(NSTimer *)timer {
    (void)timer;
    NSString *message = [NSString stringWithFormat:
        @"Timed out after %.1fs waiting for %lu synthetic click(s). Received %lu click(s). The target app may be dropping events, the window may not be frontmost, or the display may be lagging.",
        self.timeout, (unsigned long)self.targets.count, (unsigned long)self.clicks.count];
    [self finishWithPass:NO message:message];
}

- (void)postSyntheticClickAtTarget:(NSDictionary *)target {
    if (self.finished) return;
    CGPoint point = CGPointMake(self.displayBounds.origin.x + [target[@"x"] doubleValue],
                                self.displayBounds.origin.y + [target[@"y"] doubleValue]);
    CGWarpMouseCursorPosition(point);
    usleep(15000);

    CGEventRef moveEvent = CGEventCreateMouseEvent(NULL, kCGEventMouseMoved, point, kCGMouseButtonLeft);
    if (moveEvent) {
        CGEventPost(kCGHIDEventTap, moveEvent);
        CFRelease(moveEvent);
    }
    usleep(10000);
    CGEventRef downEvent = CGEventCreateMouseEvent(NULL, kCGEventLeftMouseDown, point, kCGMouseButtonLeft);
    if (downEvent) {
        CGEventSetIntegerValueField(downEvent, kCGMouseEventClickState, 1);
        CGEventPost(kCGHIDEventTap, downEvent);
        CFRelease(downEvent);
    }
    usleep(30000);
    CGEventRef upEvent = CGEventCreateMouseEvent(NULL, kCGEventLeftMouseUp, point, kCGMouseButtonLeft);
    if (upEvent) {
        CGEventSetIntegerValueField(upEvent, kCGMouseEventClickState, 1);
        CGEventPost(kCGHIDEventTap, upEvent);
        CFRelease(upEvent);
    }
}

- (void)beginClicks:(NSTimer *)timer {
    (void)timer;
    if (self.finished) return;

    if (self.gclickPath.length > 0) {
        NSFileManager *fm = [NSFileManager defaultManager];
        if (![fm isExecutableFileAtPath:self.gclickPath]) {
            [self finishWithPass:NO
                         message:[NSString stringWithFormat:@"gclick helper is not executable: %@", self.gclickPath]];
            return;
        }
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            for (NSDictionary *target in self.targets) {
                if (self.finished) break;
                NSTask *task = [[NSTask alloc] init];
                task.launchPath = self.gclickPath;
                task.arguments = @[
                    [NSString stringWithFormat:@"%.2f", [target[@"x"] doubleValue]],
                    [NSString stringWithFormat:@"%.2f", [target[@"y"] doubleValue]],
                    @"--count", @"1", @"--delay", @"0",
                ];
                NSPipe *errPipe = [NSPipe pipe];
                NSPipe *outPipe = [NSPipe pipe];
                task.standardError = errPipe;
                task.standardOutput = outPipe;
                @try {
                    [task launch];
                    [task waitUntilExit];
                } @catch (NSException *exception) {
                    NSString *message = [NSString stringWithFormat:@"Could not launch gclick: %@", exception.reason ?: @"unknown error"];
                    dispatch_async(dispatch_get_main_queue(), ^{
                        [self finishWithPass:NO message:message];
                    });
                    return;
                }
                if (task.terminationStatus != 0) {
                    NSData *errData = [errPipe.fileHandleForReading readDataToEndOfFile];
                    NSString *errText = [[NSString alloc] initWithData:errData encoding:NSUTF8StringEncoding] ?: @"";
                    errText = [errText stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
                    if (errText.length == 0) errText = @"gclick exited with an error.";
                    dispatch_async(dispatch_get_main_queue(), ^{
                        [self finishWithPass:NO message:errText];
                    });
                    return;
                }
                [NSThread sleepForTimeInterval:0.25];
            }
        });
        return;
    }

    if (self.selfTest) {
        if (!CGPreflightPostEventAccess()) {
            [self finishWithPass:NO
                         message:@"Post Event permission is missing. Run: ghostdesk -m <ID> permissions accessibility, enable the helper, then retry."];
            return;
        }
        for (NSUInteger i = 0; i < self.targets.count; i++) {
            NSDictionary *target = self.targets[i];
            NSTimeInterval delay = 0.20 + 0.40 * (NSTimeInterval)i;
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delay * NSEC_PER_SEC)),
                           dispatch_get_main_queue(), ^{
                [self postSyntheticClickAtTarget:target];
            });
        }
    }
    // No gclick and no self-test: listen only. An external driver posts clicks.
}

- (void)receiveMouseDown:(NSEvent *)event inView:(GDProbeView *)view {
    if (self.finished) return;
    NSPoint local = [view convertPoint:event.locationInWindow fromView:nil];
    double gx = local.x;
    double gy = (double)self.displayBounds.size.height - (double)local.y;

    NSInteger bestIndex = -1;
    double bestError = DBL_MAX;
    for (NSUInteger i = 0; i < self.targets.count; i++) {
        if ([self.hitTargets containsObject:@(i)]) continue;
        NSDictionary *target = self.targets[i];
        double ex = self.displayBounds.origin.x + [target[@"x"] doubleValue];
        double ey = self.displayBounds.origin.y + [target[@"y"] doubleValue];
        double error = hypot(gx - ex, gy - ey);
        if (error < bestError) {
            bestError = error;
            bestIndex = (NSInteger)i;
        }
    }

    BOOL ok = (bestIndex >= 0 && bestError <= self.tolerance + 1e-6);
    NSMutableDictionary *click = [NSMutableDictionary dictionary];
    click[@"x"] = @(round(gx * 10.0) / 10.0);
    click[@"y"] = @(round(gy * 10.0) / 10.0);
    click[@"error_px"] = @(round(bestError * 100.0) / 100.0);
    click[@"ok"] = @(ok);
    if (ok) {
        [self.hitTargets addObject:@(bestIndex)];
        click[@"target"] = self.targets[(NSUInteger)bestIndex][@"label"];
    } else {
        click[@"target"] = @"";
    }
    [self.clicks addObject:click];
    [view setNeedsDisplay:YES];

    if (self.hitTargets.count == self.targets.count) {
        [self finishWithPass:YES message:@"All synthetic clicks landed on their targets."];
    } else if (self.clicks.count >= self.targets.count) {
        [self finishWithPass:NO
                     message:@"A synthetic click landed away from its target coordinate. Check the display scale, origin and target window."];
    }
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    NSScreen *screen = [NSScreen screens].firstObject;
    if (!screen) {
        [self finishWithPass:NO message:@"No display found in this Aqua session."];
        return;
    }
    NSNumber *screenNumber = screen.deviceDescription[@"NSScreenNumber"];
    if (!screenNumber) {
        [self finishWithPass:NO message:@"Could not read the current display ID."];
        return;
    }
    self.displayID = [screenNumber unsignedIntValue];
    self.displayBounds = CGDisplayBounds(self.displayID);

    NSRect frame = screen.frame;
    self.window = [[GDProbeWindow alloc] initWithContentRect:frame
                                                   styleMask:NSBorderlessWindowMask
                                                     backing:NSBackingStoreBuffered
                                                       defer:NO
                                                      screen:screen];
    self.window.level = NSScreenSaverWindowLevel;
    self.window.opaque = YES;
    self.window.backgroundColor = [NSColor colorWithCalibratedRed:0.055 green:0.070 blue:0.115 alpha:1.0];
    self.window.releasedWhenClosed = NO;
    self.window.hidesOnDeactivate = NO;
    self.window.hasShadow = NO;
    self.window.acceptsMouseMovedEvents = YES;
    self.window.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                                     NSWindowCollectionBehaviorStationary |
                                     NSWindowCollectionBehaviorFullScreenAuxiliary;

    self.view = [[GDProbeView alloc] initWithFrame:NSMakeRect(0, 0, frame.size.width, frame.size.height)];
    self.view.controller = self;
    self.view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    self.window.contentView = self.view;

    [NSApp activateIgnoringOtherApps:YES];
    [self.window makeKeyAndOrderFront:nil];
    [self.window makeFirstResponder:self.view];
    [self.view setNeedsDisplay:YES];

    [NSTimer scheduledTimerWithTimeInterval:0.8 target:self selector:@selector(beginClicks:) userInfo:nil repeats:NO];
    [NSTimer scheduledTimerWithTimeInterval:self.timeout target:self selector:@selector(timeoutFired:) userInfo:nil repeats:NO];
}

@end

static void GDPrintUsage(const char *prog) {
    fprintf(stderr,
        "Usage: %s [options]\n"
        "  --targets \"x,y;x,y\"   Screen coordinates in top-left pixels (default: 0,0;960,540)\n"
        "  --gclick PATH         Post each click with this gclick binary\n"
        "  --self-test           Post each click from this process\n"
        "  --timeout SECONDS     Give up after this many seconds (default: 8)\n"
        "  --tolerance PX        Allowed pixel error (default: 2)\n"
        "  --result PATH         Also write the JSON report to this file\n"
        "  --help                Show this help\n"
        "With neither --gclick nor --self-test, the probe only listens for external clicks.\n",
        prog);
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSString *targetsSpec = @"0,0;960,540";
        NSString *gclickPath = @"";
        NSString *resultPath = @"";
        BOOL selfTest = NO;
        double timeout = 8.0;
        double tolerance = 2.0;

        for (int i = 1; i < argc; i++) {
            NSString *arg = [NSString stringWithUTF8String:argv[i]];
            if ([arg isEqualToString:@"--help"] || [arg isEqualToString:@"-h"]) {
                GDPrintUsage(argv[0]);
                return 0;
            } else if ([arg isEqualToString:@"--targets"] && i + 1 < argc) {
                targetsSpec = [NSString stringWithUTF8String:argv[++i]];
            } else if ([arg isEqualToString:@"--gclick"] && i + 1 < argc) {
                gclickPath = [NSString stringWithUTF8String:argv[++i]];
            } else if ([arg isEqualToString:@"--result"] && i + 1 < argc) {
                resultPath = [NSString stringWithUTF8String:argv[++i]];
            } else if ([arg isEqualToString:@"--timeout"] && i + 1 < argc) {
                double value = 0.0;
                if (!GDParseDouble([NSString stringWithUTF8String:argv[++i]], &value) || value < 0.5 || value > 120.0) {
                    fprintf(stderr, "clickprobe: --timeout must be 0.5 to 120 seconds.\n");
                    return 2;
                }
                timeout = value;
            } else if ([arg isEqualToString:@"--tolerance"] && i + 1 < argc) {
                double value = 0.0;
                if (!GDParseDouble([NSString stringWithUTF8String:argv[++i]], &value) || value < 0.0 || value > 50.0) {
                    fprintf(stderr, "clickprobe: --tolerance must be 0 to 50 pixels.\n");
                    return 2;
                }
                tolerance = value;
            } else if ([arg isEqualToString:@"--self-test"]) {
                selfTest = YES;
            } else {
                fprintf(stderr, "clickprobe: unknown option '%s'.\n", argv[i]);
                GDPrintUsage(argv[0]);
                return 2;
            }
        }

        GDProbeController *controller = [[GDProbeController alloc] init];
        controller.gclickPath = gclickPath;
        controller.resultPath = resultPath;
        controller.selfTest = selfTest;
        controller.timeout = timeout;
        controller.tolerance = tolerance;

        NSArray<NSString *> *parts = [targetsSpec componentsSeparatedByString:@";"];
        for (NSString *part in parts) {
            NSString *trimmed = [part stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
            if (trimmed.length == 0) continue;
            NSArray<NSString *> *xy = [trimmed componentsSeparatedByString:@","];
            double x = 0.0, y = 0.0;
            if (xy.count != 2 || !GDParseDouble(xy[0], &x) || !GDParseDouble(xy[1], &y) || x < 0.0 || y < 0.0) {
                fprintf(stderr, "clickprobe: invalid target '%s' (use x,y).\n", part.UTF8String);
                return 2;
            }
            [controller.targets addObject:@{
                @"x": @(x),
                @"y": @(y),
                @"label": [NSString stringWithFormat:@"(%ld, %ld)", (long)llround(x), (long)llround(y)],
            }];
        }
        if (controller.targets.count == 0) {
            fprintf(stderr, "clickprobe: give at least one target coordinate.\n");
            return 2;
        }

        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        app.delegate = controller;
        [app run];
        return 0;
    }
}
