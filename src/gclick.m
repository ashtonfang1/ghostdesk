// GhostDesk monitor click helper (gclick).
// Runs inside a GhostDesk monitor's Aqua session (via `ghostdesk -m <ID> click`).
// Posts a mouse click to that monitor's own screen, not the host's screen.

#include <CoreGraphics/CoreGraphics.h>
#include <ApplicationServices/ApplicationServices.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <math.h>
#include <unistd.h>

static void print_usage(const char *prog) {
    fprintf(stderr,
        "Usage: %s [options] [x y]\n"
        "Clicks inside this GhostDesk monitor's own screen.\n"
        "With no x y, clicks at the monitor's current cursor position.\n"
        "Options:\n"
        "  --button left|right|middle   Mouse button (default: left)\n"
        "  --double                     Double-click (same as --count 2)\n"
        "  --count N                    Number of clicks, 1-20 (default: 1)\n"
        "  --delay MS                   Delay between clicks in ms (default: 80)\n"
        "  --help                       Show this help\n",
        prog);
}

static int parse_number(const char *text, double *out) {
    if (text == NULL || *text == '\0') return 0;
    char *end = NULL;
    double value = strtod(text, &end);
    if (end == text || *end != '\0' || !isfinite(value)) return 0;
    *out = value;
    return 1;
}

static void post_mouse_event(CGEventType type, CGPoint point, CGMouseButton button, int click_state) {
    CGEventRef event = CGEventCreateMouseEvent(NULL, type, point, button);
    if (event == NULL) return;
    if (click_state > 0) {
        CGEventSetIntegerValueField(event, kCGMouseEventClickState, click_state);
    }
    CGEventPost(kCGHIDEventTap, event);
    CFRelease(event);
}

int main(int argc, const char *argv[]) {
    const char *button_name = "left";
    int count = 1;
    int delay_ms = 80;
    int have_x = 0;
    int have_y = 0;
    double x = 0.0;
    double y = 0.0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
            print_usage(argv[0]);
            return 0;
        } else if (strcmp(argv[i], "--button") == 0) {
            if (i + 1 >= argc) { print_usage(argv[0]); return 1; }
            button_name = argv[++i];
        } else if (strcmp(argv[i], "--double") == 0) {
            count = 2;
        } else if (strcmp(argv[i], "--count") == 0) {
            if (i + 1 >= argc) { print_usage(argv[0]); return 1; }
            double value = 0.0;
            if (!parse_number(argv[++i], &value) || value < 1 || value > 20 || value != (int)value) {
                fprintf(stderr, "gclick: invalid --count value (use 1-20).\n");
                return 1;
            }
            count = (int)value;
        } else if (strcmp(argv[i], "--delay") == 0) {
            if (i + 1 >= argc) { print_usage(argv[0]); return 1; }
            double value = 0.0;
            if (!parse_number(argv[++i], &value) || value < 0 || value > 5000 || value != (int)value) {
                fprintf(stderr, "gclick: invalid --delay value (use 0-5000 ms).\n");
                return 1;
            }
            delay_ms = (int)value;
        } else if (argv[i][0] == '-') {
            fprintf(stderr, "gclick: unknown option '%s'.\n", argv[i]);
            print_usage(argv[0]);
            return 1;
        } else if (!have_x) {
            if (!parse_number(argv[i], &x)) {
                fprintf(stderr, "gclick: invalid x coordinate '%s'.\n", argv[i]);
                return 1;
            }
            have_x = 1;
        } else if (!have_y) {
            if (!parse_number(argv[i], &y)) {
                fprintf(stderr, "gclick: invalid y coordinate '%s'.\n", argv[i]);
                return 1;
            }
            have_y = 1;
        } else {
            fprintf(stderr, "gclick: too many arguments.\n");
            print_usage(argv[0]);
            return 1;
        }
    }

    if (have_x != have_y) {
        fprintf(stderr, "gclick: give both x and y, or neither to click at the current cursor.\n");
        return 1;
    }

    CGMouseButton button = kCGMouseButtonLeft;
    CGEventType down_type = kCGEventLeftMouseDown;
    CGEventType up_type = kCGEventLeftMouseUp;
    if (strcmp(button_name, "left") == 0) {
        button = kCGMouseButtonLeft;
        down_type = kCGEventLeftMouseDown;
        up_type = kCGEventLeftMouseUp;
    } else if (strcmp(button_name, "right") == 0) {
        button = kCGMouseButtonRight;
        down_type = kCGEventRightMouseDown;
        up_type = kCGEventRightMouseUp;
    } else if (strcmp(button_name, "middle") == 0) {
        button = kCGMouseButtonCenter;
        down_type = kCGEventOtherMouseDown;
        up_type = kCGEventOtherMouseUp;
    } else {
        fprintf(stderr, "gclick: invalid button '%s' (use left, right, or middle).\n", button_name);
        return 1;
    }

    if (!CGPreflightPostEventAccess()) {
        fprintf(stderr,
            "gclick: Post Event permission is not granted inside this GhostDesk monitor.\n"
            "Open System Settings -> Privacy & Security -> Accessibility in the monitor session\n"
            "and add/enable %s, then try again.\n", argv[0]);
        return 2;
    }

    CGPoint point;
    if (have_x) {
        point = CGPointMake(x, y);
    } else {
        CGEventRef current = CGEventCreate(NULL);
        if (current == NULL) {
            fprintf(stderr, "gclick: could not read the monitor cursor position.\n");
            return 1;
        }
        point = CGEventGetLocation(current);
        CFRelease(current);
    }

    CGWarpMouseCursorPosition(point);
    usleep(15000);
    post_mouse_event(kCGEventMouseMoved, point, kCGMouseButtonLeft, 0);

    for (int i = 0; i < count; i++) {
        int click_state = i + 1;
        post_mouse_event(down_type, point, button, click_state);
        usleep(25000);
        post_mouse_event(up_type, point, button, click_state);
        if (i + 1 < count && delay_ms > 0) {
            usleep((useconds_t)delay_ms * 1000);
        }
    }
    return 0;
}
