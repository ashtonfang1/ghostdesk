// GhostDesk Native Virtual Monitor Daemon & Display Inspector (vdisplay.m)
// Creates an isolated CGVirtualDisplay monitor inside the secondary user's Aqua session
// using dynamic Objective-C runtime lookup (zero private SDK headers required).
// Pass `--info` to inspect active CGDirectDisplayIDs and bounds inside the current session.

#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#include <signal.h>

@protocol GDVirtualDisplayModeProto <NSObject>
- (instancetype)initWithWidth:(unsigned int)width height:(unsigned int)height refreshRate:(double)refreshRate;
@end

@protocol GDVirtualDisplaySettingsProto <NSObject>
- (void)setHiDPI:(unsigned int)hiDPI;
- (void)setModes:(NSArray *)modes;
@end

@protocol GDVirtualDisplayDescriptorProto <NSObject>
- (void)setName:(NSString *)name;
- (void)setMaxPixelsWide:(unsigned int)width;
- (void)setMaxPixelsHigh:(unsigned int)height;
- (void)setSizeInMillimeters:(CGSize)size;
- (void)setVendorID:(unsigned int)vendorID;
- (void)setProductID:(unsigned int)productID;
- (void)setSerialNum:(unsigned int)serialNum;
- (void)setQueue:(dispatch_queue_t)queue;
@end

@protocol GDVirtualDisplayProto <NSObject>
- (instancetype)initWithDescriptor:(id)descriptor;
- (BOOL)applySettings:(id)settings;
- (unsigned int)displayID;
@end

static volatile sig_atomic_t gStopRequested = 0;

static void handleStopSignal(int sig) {
    (void)sig;
    gStopRequested = 1;
}

static void writeStateFile(NSString *path, NSString *content) {
    if (!path || path.length == 0) return;
    NSError *err = nil;
    [content writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:&err];
}

static int printActiveDisplays(void) {
    uint32_t maxDisplays = 16;
    CGDirectDisplayID activeDisplays[16];
    uint32_t displayCount = 0;
    CGError err = CGGetActiveDisplayList(maxDisplays, activeDisplays, &displayCount);
    if (err != kCGErrorSuccess) {
        printf("CGGetActiveDisplayList failed (error=%d) — process may not be inside an active Aqua GUI session.\n", (int)err);
        return 1;
    }
    printf("Active displays in current Aqua session: %u\n", displayCount);
    for (uint32_t i = 0; i < displayCount; i++) {
        CGDirectDisplayID d = activeDisplays[i];
        CGRect bounds = CGDisplayBounds(d);
        size_t pw = CGDisplayPixelsWide(d);
        size_t ph = CGDisplayPixelsHigh(d);
        BOOL isMain = CGDisplayIsMain(d);
        printf("  [%u] displayID=%u main=%s logical=%.0fx%.0f@(%.0f,%.0f) pixels=%zux%zu\n",
               i, (unsigned int)d, isMain ? "yes" : "no",
               bounds.size.width, bounds.size.height,
               bounds.origin.x, bounds.origin.y, pw, ph);
    }
    return 0;
}

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        unsigned int width = 1920;
        unsigned int height = 1080;
        double refresh = 60.0;
        unsigned int hiDPI = 0;
        BOOL infoOnly = NO;
        NSString *name = @"GhostDesk Monitor";
        NSString *stateFile = @"/Users/Shared/ghostdesk/display_state";

        for (int i = 1; i < argc; i++) {
            NSString *arg = [NSString stringWithUTF8String:argv[i]];
            if ([arg isEqualToString:@"--info"]) {
                infoOnly = YES;
            } else if ([arg isEqualToString:@"--width"] && i + 1 < argc) {
                width = (unsigned int)atoi(argv[++i]);
            } else if ([arg isEqualToString:@"--height"] && i + 1 < argc) {
                height = (unsigned int)atoi(argv[++i]);
            } else if ([arg isEqualToString:@"--refresh"] && i + 1 < argc) {
                refresh = atof(argv[++i]);
            } else if ([arg isEqualToString:@"--hidpi"]) {
                hiDPI = 1;
            } else if ([arg isEqualToString:@"--no-hidpi"]) {
                hiDPI = 0;
            } else if ([arg isEqualToString:@"--name"] && i + 1 < argc) {
                name = [NSString stringWithUTF8String:argv[++i]];
            } else if ([arg isEqualToString:@"--state-file"] && i + 1 < argc) {
                stateFile = [NSString stringWithUTF8String:argv[++i]];
            }
        }

        if (infoOnly) {
            return printActiveDisplays();
        }

        if (width < 640) width = 640;
        if (height < 480) height = 480;
        if (width > 3840) width = 3840;
        if (height > 2160) height = 2160;
        if (refresh < 30.0 || refresh > 120.0) refresh = 60.0;

        Class descCls = NSClassFromString(@"CGVirtualDisplayDescriptor");
        Class modeCls = NSClassFromString(@"CGVirtualDisplayMode");
        Class settingsCls = NSClassFromString(@"CGVirtualDisplaySettings");
        Class dispCls = NSClassFromString(@"CGVirtualDisplay");

        if (!descCls || !modeCls || !settingsCls || !dispCls) {
            writeStateFile(stateFile, @"FALLBACK (screensharingd virtual framebuffer; CGVirtualDisplay unavailable)\n");
            return 0;
        }

        unsigned int maxW = hiDPI ? (width * 2) : width;
        unsigned int maxH = hiDPI ? (height * 2) : height;
        double ppi = hiDPI ? 144.0 : 110.0;
        CGSize mmSize = CGSizeMake(25.4 * (double)width / ppi, 25.4 * (double)height / ppi);

        id<GDVirtualDisplayDescriptorProto> desc = (id<GDVirtualDisplayDescriptorProto>)[[descCls alloc] init];
        if (!desc ||
            ![desc respondsToSelector:@selector(setName:)] ||
            ![desc respondsToSelector:@selector(setMaxPixelsWide:)] ||
            ![desc respondsToSelector:@selector(setMaxPixelsHigh:)] ||
            ![desc respondsToSelector:@selector(setSizeInMillimeters:)]) {
            writeStateFile(stateFile, @"FALLBACK (CGVirtualDisplayDescriptor selector mismatch)\n");
            return 0;
        }

        if ([desc respondsToSelector:@selector(setQueue:)]) {
            [desc setQueue:dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_HIGH, 0)];
        }
        [desc setName:name];
        [desc setMaxPixelsWide:maxW];
        [desc setMaxPixelsHigh:maxH];
        [desc setSizeInMillimeters:mmSize];
        if ([desc respondsToSelector:@selector(setVendorID:)])  [desc setVendorID:0xEEEE];
        if ([desc respondsToSelector:@selector(setProductID:)]) [desc setProductID:0x4744];
        if ([desc respondsToSelector:@selector(setSerialNum:)]) [desc setSerialNum:0x0002];

        id modeAlloc = [modeCls alloc];
        if (![modeAlloc respondsToSelector:@selector(initWithWidth:height:refreshRate:)]) {
            writeStateFile(stateFile, @"FALLBACK (CGVirtualDisplayMode selector mismatch)\n");
            return 0;
        }
        id<GDVirtualDisplayModeProto> primaryMode = [(id<GDVirtualDisplayModeProto>)modeAlloc initWithWidth:width height:height refreshRate:refresh];
        NSMutableArray *modes = [NSMutableArray arrayWithObject:primaryMode];
        if (hiDPI) {
            id<GDVirtualDisplayModeProto> backingMode = [(id<GDVirtualDisplayModeProto>)[modeCls alloc] initWithWidth:maxW height:maxH refreshRate:refresh];
            if (backingMode) [modes addObject:backingMode];
        }

        id<GDVirtualDisplaySettingsProto> settings = (id<GDVirtualDisplaySettingsProto>)[[settingsCls alloc] init];
        if ([settings respondsToSelector:@selector(setHiDPI:)]) [settings setHiDPI:hiDPI];
        if ([settings respondsToSelector:@selector(setModes:)]) [settings setModes:modes];

        id dispAlloc = [dispCls alloc];
        if (![dispAlloc respondsToSelector:@selector(initWithDescriptor:)]) {
            writeStateFile(stateFile, @"FALLBACK (CGVirtualDisplay init selector mismatch)\n");
            return 0;
        }
        id<GDVirtualDisplayProto> display = [(id<GDVirtualDisplayProto>)dispAlloc initWithDescriptor:desc];
        if (!display) {
            writeStateFile(stateFile, @"FALLBACK (session virtual framebuffer active)\n");
            return 0;
        }

        if ([display respondsToSelector:@selector(applySettings:)]) {
            BOOL ok = [display applySettings:settings];
            if (!ok) {
                writeStateFile(stateFile, @"FALLBACK (virtual display mode rejected; session framebuffer active)\n");
                return 0;
            }
        }

        unsigned int dispID = [display respondsToSelector:@selector(displayID)] ? [display displayID] : 0;
        NSString *scaleTag = hiDPI ? @"HiDPI" : @"1x";
        NSString *status = [NSString stringWithFormat:@"ACTIVE %ux%u@%.0fHz %@ (displayID=%u)\n", width, height, refresh, scaleTag, dispID];
        writeStateFile(stateFile, status);
        fprintf(stdout, "[vdisplay] %s", [status UTF8String]);
        fflush(stdout);

        signal(SIGTERM, handleStopSignal);
        signal(SIGINT, handleStopSignal);

        while (!gStopRequested) {
            @autoreleasepool {
                [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode
                                         beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.25]];
                // runMode: returns immediately when no sources are attached; sleep so we never busy-spin.
                [NSThread sleepForTimeInterval:0.05];
            }
        }

        writeStateFile(stateFile, @"STOPPED\n");
        (void)display;
    }
    return 0;
}
