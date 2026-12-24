/* An isolated compositor for the exact KDE output-management wire protocol. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <wayland-server.h>
#include "dpms-server.h"
#include "device-server.h"
#include "management-server.h"

struct screen {
    const char *name;
    int index;
    const char *edid;
};

/* The Python fixture writes the bytes represented by these strings to fake sysfs. */
static struct screen screens[2];
static int binding_count;
static struct wl_event_source *mode_timer;

struct mode {
    struct wl_resource *resource;
    int rate;
    bool removed;
};
struct device {
    struct wl_resource *resource;
    struct screen *screen;
    struct mode modes[4];
    int selected;
    int ticks_until_done;
};
struct enumeration {
    struct wl_client *client;
    struct device devices[2];
    struct wl_listener destroy;
    struct enumeration *next;
};
static struct enumeration *enumerations;

struct transaction {
    struct device *device;
    struct mode *mode;
    bool invalid;
};

static void event(const char *kind, const char *name, int rate)
{
    FILE *log = fopen("events", "a");
    fprintf(log, "%s %s %d\n", kind, name, rate);
    fclose(log);
}

static bool scenario(const char *expected)
{
    FILE *input = fopen("scenario", "r");
    char value[64] = "";
    if (input) {
        (void)fscanf(input, "%63s", value);
        fclose(input);
    }
    return !strcmp(value, expected);
}

static int right_rate(void)
{
    int rate = 160000;
    FILE *input = fopen("right-rate", "r");
    if (input) {
        (void)fscanf(input, "%d", &rate);
        fclose(input);
    }
    return rate;
}

static void save_rate(int rate)
{
    FILE *output = fopen("right-rate.tmp", "w");
    fprintf(output, "%d\n", rate);
    fclose(output);
    rename("right-rate.tmp", "right-rate");
}

static void release(struct wl_client *client, struct wl_resource *resource)
{
    (void)client;
    wl_resource_destroy(resource);
}

static const struct kde_output_device_mode_v2_interface mode_requests = {.release = release};
static const struct kde_output_device_v2_interface device_requests = {.release = release};

static void announce_device(struct wl_resource *registry, struct device *device,
                            struct screen *screen, bool reverse)
{
    struct wl_client *client = wl_resource_get_client(registry);
    int version = wl_resource_get_version(registry);
    device->screen = screen;
    device->resource = wl_resource_create(client, &kde_output_device_v2_interface, version, 0);
    wl_resource_set_implementation(device->resource, &device_requests, device, NULL);
    kde_output_device_registry_v2_send_output(registry, device->resource);

    struct wl_resource *resource = device->resource;
    kde_output_device_v2_send_name(resource, screen->name);
    kde_output_device_v2_send_uuid(resource, screen->name);
    kde_output_device_v2_send_edid(resource, screen->edid);
    kde_output_device_v2_send_geometry(resource, screen->index * 1920, 0, 596, 335,
                                      0, "JamesOS", "Fixture", 0);
    kde_output_device_v2_send_scale(resource, wl_fixed_from_int(2));
    kde_output_device_v2_send_enabled(resource, 1);
    kde_output_device_v2_send_priority(resource, screen->index + 1);
    kde_output_device_v2_send_high_dynamic_range(resource, screen->index == 0 || scenario("hdr"));
    kde_output_device_v2_send_wide_color_gamut(resource, screen->index == 0);
    kde_output_device_v2_send_vrr_policy(resource, screen->index ? 2 : 0);
    kde_output_device_v2_send_rgb_range(resource, 0);
    kde_output_device_v2_send_icc_profile_path(resource, "");
    kde_output_device_v2_send_sdr_brightness(resource, 600);
    kde_output_device_v2_send_overscan(resource, 0);
    kde_output_device_v2_send_max_bits_per_color(resource, 0);
    kde_output_device_v2_send_replication_source(resource, "");
    kde_output_device_v2_send_color_profile_source(resource, 0);
    kde_output_device_v2_send_hdr_color_profile_source(resource, 0);
    kde_output_device_v2_send_hdr_icc_profile_path(resource, "");

    const int rates[] = {160000, 59997, 120000, 60000};
    struct wl_resource *current = NULL;
    const bool temporary_modes = screen->index && scenario("120-without-160");
    const int selected = temporary_modes ? 120000 : (screen->index ? right_rate() : 160000);
    device->selected = selected;
    if (temporary_modes) {
        event("sample-without-160", screen->name, selected);
    }
    for (int index = 0; index < 4; ++index) {
        const int slot = reverse ? 3 - index : index;
        if (temporary_modes && rates[slot] == 160000) {
            continue;
        }
        struct mode *mode = &device->modes[slot];
        mode->rate = rates[slot];
        mode->resource = wl_resource_create(client, &kde_output_device_mode_v2_interface, version, 0);
        wl_resource_set_implementation(mode->resource, &mode_requests, mode, NULL);
        kde_output_device_v2_send_mode(resource, mode->resource);
        kde_output_device_mode_v2_send_size(mode->resource, 3840, 2160);
        kde_output_device_mode_v2_send_refresh(mode->resource, mode->rate);
        if (mode->rate == 59997) {
            kde_output_device_mode_v2_send_preferred(mode->resource);
        }
        if (mode->rate == selected) {
            current = mode->resource;
        }
    }
    if (current) {
        kde_output_device_v2_send_current_mode(resource, current);
    }
    kde_output_device_v2_send_done(resource);
}

static void send_current_mode(struct device *device, int rate)
{
    for (int index = 0; index < 4; ++index) {
        const struct mode *mode = &device->modes[index];
        if (mode->resource && !mode->removed && mode->rate == rate) {
            kde_output_device_v2_send_current_mode(device->resource, mode->resource);
            device->selected = rate;
            return;
        }
    }
}

static void send_selection(struct device *device, int rate)
{
    send_current_mode(device, rate);
    kde_output_device_v2_send_done(device->resource);
}

static void change_away_and_back(struct device *right, bool one_group)
{
    send_current_mode(right, 120000);
    event("user", right->screen->name, 120000);
    if (!one_group) {
        kde_output_device_v2_send_done(right->resource);
    }
    send_selection(right, 59997);
    event("user", right->screen->name, 59997);
}

static int observe_fixture_changes(void *data)
{
    (void)data;
    const int rate = right_rate();
    const bool temporary_modes = scenario("120-without-160");
    const bool one_group = scenario("dwell-one-group");
    const bool swing = (one_group || scenario("dwell-swing")) && rate == 59997;
    const bool moved_layout = scenario("dwell-layout-swing") && rate == 59997;
    for (struct enumeration *view = enumerations; view; view = view->next) {
        struct device *right = &view->devices[1];
        if (right->ticks_until_done > 0 && --right->ticks_until_done == 0) {
            kde_output_device_v2_send_done(right->resource);
            event("readback", right->screen->name, right->selected);
        }
        if (swing && right->selected == 59997) {
            change_away_and_back(right, one_group);
        } else if (moved_layout && right->selected == 59997) {
            kde_output_device_v2_send_geometry(right->resource, 2048, 0, 596, 335, 0, "JamesOS", "Fixture", 0);
            kde_output_device_v2_send_geometry(right->resource, 1920, 0, 596, 335, 0, "JamesOS", "Fixture", 0);
            kde_output_device_v2_send_done(right->resource);
        } else if (temporary_modes && right->selected != 120000) {
            if (!right->modes[0].removed && right->modes[0].resource) {
                kde_output_device_mode_v2_send_removed(right->modes[0].resource);
                right->modes[0].removed = true;
            }
            send_selection(right, 120000);
            event("sample-without-160", right->screen->name, 120000);
        } else if (!temporary_modes && right->selected != rate) {
            send_selection(right, rate);
            event("user", right->screen->name, rate);
        }
    }
    wl_event_source_timer_update(mode_timer, 20);
    return 0;
}

static void free_enumeration(struct wl_listener *listener, void *data)
{
    (void)data;
    struct enumeration *view = wl_container_of(listener, view, destroy);
    struct enumeration **previous = &enumerations;
    while (*previous != view) {
        previous = &(*previous)->next;
    }
    *previous = view->next;
    free(view);
}

static void bind_devices(struct wl_client *client, void *data, uint32_t version, uint32_t id)
{
    (void)data;
    struct wl_resource *resource = wl_resource_create(client, &kde_output_device_registry_v2_interface,
                                                      version, id);
    struct enumeration *view = calloc(1, sizeof(*view));
    view->client = client;
    view->next = enumerations;
    enumerations = view;
    view->destroy.notify = free_enumeration;
    wl_client_add_destroy_listener(client, &view->destroy);
    const bool reverse = ++binding_count % 2;
    event("enumerated", reverse ? "right-first" : "left-first", binding_count);
    for (int index = 0; index < 2; ++index) {
        int slot = reverse ? 1 - index : index;
        announce_device(resource, &view->devices[slot], &screens[slot], reverse);
    }
}

static const struct wl_output_interface output_requests = {.release = release};

static void bind_output(struct wl_client *client, void *data, uint32_t version, uint32_t id)
{
    struct wl_resource *resource = wl_resource_create(client, &wl_output_interface, version, id);
    const struct screen *screen = data;
    wl_resource_set_implementation(resource, &output_requests, data, NULL);
    wl_output_send_name(resource, screen->name);
    wl_output_send_done(resource);
}

static const struct org_kde_kwin_dpms_interface dpms_requests = {.release = release};

static void get_dpms(struct wl_client *client, struct wl_resource *manager, uint32_t id,
                     struct wl_resource *output)
{
    (void)manager;
    struct wl_resource *resource = wl_resource_create(client, &org_kde_kwin_dpms_interface, 1, id);
    wl_resource_set_implementation(resource, &dpms_requests, NULL, NULL);
    org_kde_kwin_dpms_send_supported(resource, 1);
    const bool mode_conflict = scenario("dpms-off-with-output-mode");
    org_kde_kwin_dpms_send_mode(resource, (scenario("dpms-off") || mode_conflict) ? 3 : 0);
    if (mode_conflict) {
        wl_output_send_mode(output, 0, 3840, 2160, 160000);
    }
    org_kde_kwin_dpms_send_done(resource);
}

static const struct org_kde_kwin_dpms_manager_interface dpms_manager_requests = {.get = get_dpms};

static void bind_dpms(struct wl_client *client, void *data, uint32_t version, uint32_t id)
{
    (void)data;
    struct wl_resource *resource = wl_resource_create(client, &org_kde_kwin_dpms_manager_interface, version, id);
    wl_resource_set_implementation(resource, &dpms_manager_requests, NULL, NULL);
}

static void set_mode(struct wl_client *client, struct wl_resource *config,
                     struct wl_resource *output, struct wl_resource *mode)
{
    (void)client;
    struct transaction *change = wl_resource_get_user_data(config);
    change->device = wl_resource_get_user_data(output);
    change->mode = wl_resource_get_user_data(mode);
    event("mode", change->device->screen->name, change->mode->rate);
    change->invalid = scenario("invalidate-at-apply") || change->device->screen->index != 1
        || change->mode->removed;
    if (change->mode->rate == 160000 && (scenario("reject-restore") || scenario("rejection-swing"))) {
        change->invalid = true;
    }
    if (change->mode->rate != 160000 && scenario("reject")) {
        change->invalid = true;
    }
    bool owned_by_target = false;
    for (int i = 0; i < 4; ++i) {
        owned_by_target |= &change->device->modes[i] == change->mode;
    }
    change->invalid |= !owned_by_target;
}

static void apply_config(struct wl_client *client, struct wl_resource *resource)
{
    const struct transaction *change = wl_resource_get_user_data(resource);
    if (!change->mode || change->invalid) {
        if (change->mode && change->mode->rate == 160000 && scenario("rejection-swing")) {
            send_current_mode(change->device, 120000);
            event("user", change->device->screen->name, 120000);
            kde_output_configuration_v2_send_failed(resource);
            send_selection(change->device, 59997);
            event("user", change->device->screen->name, 59997);
        } else {
            kde_output_configuration_v2_send_failed(resource);
        }
        return;
    }
    if (scenario("ack-without-readback")) {
        kde_output_configuration_v2_send_applied(resource);
        return;
    }
    save_rate(change->mode->rate);
    change->device->selected = change->mode->rate;
    kde_output_device_v2_send_current_mode(change->device->resource, change->mode->resource);
    if (scenario("delayed-done")) {
        change->device->ticks_until_done = 3;
        kde_output_configuration_v2_send_applied(resource);
    } else {
        kde_output_device_v2_send_done(change->device->resource);
        kde_output_configuration_v2_send_applied(resource);
    }
    if (change->mode->rate == 160000 && scenario("pause-after-restore")) {
        // Deliver the apply response but hold the roundtrip completion until
        // the test has killed the service including its native worker.
        wl_client_flush(client);
        event("applied", change->device->screen->name, change->mode->rate);
        for (int wait = 0; scenario("pause-after-restore") && wait < 500; ++wait) {
            usleep(10000);
        }
    } else {
        event("applied", change->device->screen->name, change->mode->rate);
    }
}

static const struct kde_output_configuration_v2_interface config_requests = {
    .mode = set_mode, .apply = apply_config, .destroy = release,
};

static void free_change(struct wl_resource *resource)
{
    free(wl_resource_get_user_data(resource));
}

static void create_config(struct wl_client *client, struct wl_resource *manager, uint32_t id)
{
    (void)manager;
    struct wl_resource *resource = wl_resource_create(client, &kde_output_configuration_v2_interface, 1, id);
    wl_resource_set_implementation(resource, &config_requests, calloc(1, sizeof(struct transaction)), free_change);
    event("create", "-", 0);
    for (int wait = 0; scenario("pause-before-apply") && wait < 500; ++wait) {
        usleep(10000);
    }
    struct enumeration *view = enumerations;
    while (view && view->client != client) {
        view = view->next;
    }
    if (!view) {
        return;
    }
    struct device *right = &view->devices[1];
    if (scenario("missing-mode")) {
        right->modes[1].removed = true;
        kde_output_device_mode_v2_send_removed(right->modes[1].resource);
    } else if (scenario("replaced-edid")) {
        kde_output_device_v2_send_edid(right->resource, screens[0].edid);
    } else if (scenario("moved-layout")) {
        kde_output_device_v2_send_geometry(right->resource, 2048, 0, 596, 335, 0, "JamesOS", "Fixture", 0);
    } else if (scenario("guard-swing") && right->selected == 59997) {
        change_away_and_back(right, true);
    }
    kde_output_device_v2_send_done(right->resource);
}

static const struct kde_output_management_v2_interface management_requests = {
    .create_configuration = create_config,
};

static void bind_management(struct wl_client *client, void *data, uint32_t version, uint32_t id)
{
    (void)data;
    struct wl_resource *resource = wl_resource_create(client, &kde_output_management_v2_interface,
                                                      version, id);
    wl_resource_set_implementation(resource, &management_requests, NULL, NULL);
}

int main(int argc, char **argv)
{
    if (argc != 5 || chdir(argv[1]) < 0) {
        return 1;
    }
    screens[0] = (struct screen){"DP-3", 0, argv[3]};
    screens[1] = (struct screen){"DP-2", 1, argv[4]};
    struct wl_display *display = wl_display_create();
    if (!display || wl_display_add_socket(display, argv[2]) < 0) {
        return 1;
    }
    wl_global_create(display, &kde_output_device_registry_v2_interface, 22, NULL, bind_devices);
    wl_global_create(display, &kde_output_management_v2_interface, 1, NULL, bind_management);
    wl_global_create(display, &org_kde_kwin_dpms_manager_interface, 1, NULL, bind_dpms);
    for (int index = 0; index < 2; ++index) {
        wl_global_create(display, &wl_output_interface, 4, &screens[index], bind_output);
    }
    mode_timer = wl_event_loop_add_timer(wl_display_get_event_loop(display), observe_fixture_changes, NULL);
    wl_event_source_timer_update(mode_timer, 20);
    wl_display_run(display);
    wl_display_destroy(display);
    return 0;
}
