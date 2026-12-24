/* Test only. Exercise the real virtual reader's open/close on the daemon's
 * stack, with the same reentrant main context as synchronous libgusb I/O. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <gio/gio.h>
#include <glib/gstdio.h>

#define DIR "/run/claim-test/"

static gboolean
finish_io (gpointer data)
{
  if (g_file_test (DIR "hold", G_FILE_TEST_EXISTS))
    return G_SOURCE_CONTINUE;

  g_assert (g_file_set_contents (DIR "completed", "", 0, NULL));
  g_main_loop_quit (data);
  return G_SOURCE_REMOVE;
}

static void
nested_io (const char *operation)
{
  g_autofree char *mode = NULL;
  g_autoptr(GMainLoop) loop = g_main_loop_new (NULL, FALSE);

  if (!g_file_get_contents (DIR "hold", &mode, NULL, NULL) ||
      !g_str_equal (mode, operation))
    return;

  g_timeout_add (10, finish_io, loop);
  g_assert (g_file_set_contents (DIR "pending", operation, -1, NULL));
  g_main_loop_run (loop);
  g_assert (g_file_set_contents (DIR "returned", operation, -1, NULL));
}

gboolean
g_socket_listener_add_address (GSocketListener *listener, GSocketAddress *address,
                               GSocketType type, GSocketProtocol protocol,
                               GObject *source, GSocketAddress **effective,
                               GError **error)
{
  typeof (&g_socket_listener_add_address) real = dlsym (RTLD_NEXT, "g_socket_listener_add_address");
  if (g_str_equal (G_OBJECT_TYPE_NAME (listener), "FpiDeviceVirtualListener"))
    {
      nested_io ("open");
      if (g_unlink (DIR "timeout") == 0)
        {
          g_set_error_literal (error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT, "synthetic open timeout");
          return FALSE;
        }
    }
  return real (listener, address, type, protocol, source, effective, error);
}

void
g_socket_listener_close (GSocketListener *listener)
{
  typeof (&g_socket_listener_close) real = dlsym (RTLD_NEXT, "g_socket_listener_close");
  if (g_str_equal (G_OBJECT_TYPE_NAME (listener), "FpiDeviceVirtualListener"))
    {
      nested_io ("close");
      g_assert (g_file_set_contents (DIR "closed", "", 0, NULL));
    }
  real (listener);
}
