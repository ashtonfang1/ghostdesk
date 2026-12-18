// GhostDesk permission checker (permissions.m).
// Reports the macOS Privacy & Security grants that apply to THIS process.
// TCC grants are per responsible app or binary, so run this from the same
// terminal/app or monitor session that will run your automation.

#import <Foundation/Foundation.h>
#import <ApplicationServices/ApplicationServices.h>
#include <unistd.h>

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        BOOL json = NO;
        BOOL request = NO;
        for (int i = 1; i < argc; i++) {
            if (strcmp(argv[i], "--json") == 0) json = YES;
            else if (strcmp(argv[i], "--request") == 0) request = YES;
            else if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
                printf("Usage: %s [--json] [--request]\n", argv[0]);
                printf("  --json     Print machine-readable JSON\n");
                printf("  --request  Ask macOS to show the permission prompts\n");
                return 0;
            }
        }

        BOOL accessibility = AXIsProcessTrusted();
        BOOL postEvent = CGPreflightPostEventAccess();
        BOOL inputMonitoring = CGPreflightListenEventAccess();
        BOOL screenRecording = CGPreflightScreenCaptureAccess();

        if (request) {
            if (!accessibility) {
                NSDictionary *options = @{(__bridge NSString *)kAXTrustedCheckOptionPrompt: @YES};
                AXIsProcessTrustedWithOptions((__bridge CFDictionaryRef)options);
            }
            if (!postEvent) CGRequestPostEventAccess();
            if (!inputMonitoring) CGRequestListenEventAccess();
            if (!screenRecording) CGRequestScreenCaptureAccess();
        }

        NSString *executable = NSProcessInfo.processInfo.arguments.firstObject ?: @"";
        NSDictionary *report = @{
            @"tool": @"ghostdesk-permissions",
            @"available": @YES,
            @"pid": @(getpid()),
            @"uid": @(getuid()),
            @"user": NSUserName() ?: @"",
            @"executable": executable,
            @"accessibility": @(accessibility),
            @"post_event": @(postEvent),
            @"input_monitoring": @(inputMonitoring),
            @"screen_recording": @(screenRecording),
            @"requested": @(request),
        };

        if (json) {
            NSError *error = nil;
            NSData *data = [NSJSONSerialization dataWithJSONObject:report
                                                           options:NSJSONWritingSortedKeys
                                                             error:&error];
            if (data) {
                fwrite(data.bytes, 1, data.length, stdout);
                fputc('\n', stdout);
            } else {
                fprintf(stderr, "ghostdesk-permissions: could not encode JSON\n");
                return 1;
            }
        } else {
            printf("GhostDesk permission check\n");
            printf("Process:          %s (pid %d, user %s)\n", executable.UTF8String, getpid(), NSUserName().UTF8String);
            printf("[%s] Accessibility (control apps)\n", accessibility ? "OK  " : "MISS");
            printf("[%s] Post events (synthetic mouse and keyboard)\n", postEvent ? "OK  " : "MISS");
            printf("[%s] Input Monitoring (listen for mouse and keys)\n", inputMonitoring ? "OK  " : "MISS");
            printf("[%s] Screen Recording (screenshots and video)\n", screenRecording ? "OK  " : "MISS");
            if (!(accessibility && postEvent && inputMonitoring && screenRecording)) {
                printf("\nmacOS grants these per app or binary. Grant them to the terminal/app you run\n");
                printf("your macro from, or to the helper binary in the session where it runs.\n");
                printf("System Settings -> Privacy & Security -> Accessibility / Input Monitoring /\n");
                printf("Screen & System Audio Recording. Re-run with --request to show the prompts.\n");
            }
        }

        return (accessibility && postEvent && inputMonitoring && screenRecording) ? 0 : 1;
    }
}
