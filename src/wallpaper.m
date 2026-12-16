// GhostDesk static wallpaper helper (wallpaper.m)
// Sets a plain, static wallpaper on the current user's screens to cut GPU and
// Screen Sharing encoder work. Keeps a custom wallpaper the user chose.
// Runs inside the monitor's Aqua session; uses NSWorkspace (no Automation
// permission needed) and needs no window-server tricks beyond NSScreen.

#import <Cocoa/Cocoa.h>
#include <stdio.h>

// Only replace Apple's own default wallpapers. Any other existing image (a
// picture the user picked anywhere) is kept.
static BOOL GDIsSystemWallpaper(NSString *path) {
    if (path.length == 0) return YES;
    if ([path hasPrefix:@"/System/"]) return YES;
    if ([path hasPrefix:@"/Library/"]) return YES;
    return NO;
}

int main(int argc, const char *argv[]) {
    (void)argc;
    (void)argv;
    @autoreleasepool {
        NSFileManager *fm = [NSFileManager defaultManager];
        NSString *cacheDir = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Caches"];
        NSString *ourPath = [cacheDir stringByAppendingPathComponent:@"ghostdesk-wallpaper.png"];

        NSArray<NSScreen *> *screens = [NSScreen screens];
        if (screens.count == 0) {
            fprintf(stderr, "ghostdesk-wallpaper: no screens in this session\n");
            return 1;
        }

        NSWorkspace *ws = [NSWorkspace sharedWorkspace];
        NSMutableArray<NSScreen *> *targets = [NSMutableArray array];
        for (NSScreen *screen in screens) {
            NSURL *current = [ws desktopImageURLForScreen:screen];
            if (current.path && ![current.path isEqualToString:ourPath] && !GDIsSystemWallpaper(current.path)) continue;
            [targets addObject:screen];
        }
        if (targets.count == 0) {
            printf("Kept your custom wallpaper on %lu screen(s).\n", (unsigned long)screens.count);
            return 0;
        }

        NSError *err = nil;
        if (![fm createDirectoryAtPath:cacheDir withIntermediateDirectories:YES attributes:nil error:&err]) {
            fprintf(stderr, "ghostdesk-wallpaper: cannot create cache folder: %s\n",
                    err.localizedDescription.UTF8String ?: "error");
            return 1;
        }
        // Rebuild the small solid PNG every run so a missing or corrupt cache
        // file can never leave the desktop without a wallpaper.
        const int side = 32;
        NSBitmapImageRep *rep = [[NSBitmapImageRep alloc]
            initWithBitmapDataPlanes:NULL
                          pixelsWide:side
                          pixelsHigh:side
                       bitsPerSample:8
                     samplesPerPixel:4
                            hasAlpha:YES
                            isPlanar:NO
                      colorSpaceName:NSCalibratedRGBColorSpace
                         bytesPerRow:side * 4
                         bitsPerPixel:32];
        if (!rep) {
            fprintf(stderr, "ghostdesk-wallpaper: cannot allocate wallpaper image\n");
            return 1;
        }
        unsigned char *pixels = rep.bitmapData;
        for (int i = 0; i < side * side; i++) {
            pixels[i * 4 + 0] = 0x20;
            pixels[i * 4 + 1] = 0x24;
            pixels[i * 4 + 2] = 0x2b;
            pixels[i * 4 + 3] = 0xff;
        }
        NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        if (!png || ![png writeToFile:ourPath options:NSDataWritingAtomic error:&err]) {
            fprintf(stderr, "ghostdesk-wallpaper: cannot write wallpaper: %s\n",
                    err.localizedDescription.UTF8String ?: "error");
            return 1;
        }
        [fm setAttributes:@{ NSFilePosixPermissions: @(0644) } ofItemAtPath:ourPath error:NULL];

        NSURL *url = [NSURL fileURLWithPath:ourPath];
        NSDictionary *options = @{
            NSWorkspaceDesktopImageScalingKey: @(NSImageScaleAxesIndependently),
            NSWorkspaceDesktopImageAllowClippingKey: @YES
        };
        NSUInteger ok = 0;
        for (NSScreen *screen in targets) {
            NSError *setErr = nil;
            if ([ws setDesktopImageURL:url forScreen:screen options:options error:&setErr]) {
                ok++;
            } else {
                fprintf(stderr, "ghostdesk-wallpaper: screen update failed: %s\n",
                        setErr.localizedDescription.UTF8String ?: "error");
            }
        }
        if (ok == 0) return 1;
        printf("Static wallpaper set on %lu screen(s).\n", (unsigned long)ok);
        return 0;
    }
}
