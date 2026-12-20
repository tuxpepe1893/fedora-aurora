// Exercise the actual monitor dispatchers without fanotify privileges.
#include <unistd.h>
#include "tracker-monitor-fanotify.c"

typedef struct {
	guint files, directories, unknown, lost;
} Counts;

static void
deleted (TrackerMonitor *monitor, GFile *file, gboolean directory,
         gboolean type_known, Counts *counts)
{
	if (!type_known)
		counts->unknown++;
	else if (directory)
		counts->directories++;
	else
		counts->files++;
}

static void
lost (TrackerMonitorFanotify *monitor, Counts *counts)
{
	g_assert_null (monitor->moved_file);
	g_assert_cmpuint (g_hash_table_size (monitor->cached_events), ==, 0);
	counts->lost++;
}

static void
test_delete (void)
{
	g_autoptr (TrackerMonitorFanotify) monitor =
		g_object_new (TRACKER_TYPE_MONITOR_FANOTIFY, NULL);
	g_autoptr (GFile) file = g_file_new_for_path ("/test/child");
	Counts counts = { 0 };

	g_signal_connect (monitor, "item-deleted", G_CALLBACK (deleted), &counts);
	for (guint i = 0; i < 30000; i++)
		handle_monitor_events (monitor, file, FAN_DELETE);
	handle_monitor_events (monitor, file, FAN_DELETE | FAN_ONDIR);
	tracker_monitor_emit_deleted (TRACKER_MONITOR (monitor), file, FALSE, FALSE);
	g_assert_cmpuint (counts.files, ==, 30000);
	g_assert_cmpuint (counts.directories, ==, 1);
	g_assert_cmpuint (counts.unknown, ==, 1);
}

static void
test_overflow (void)
{
	g_autoptr (TrackerMonitorFanotify) monitor =
		g_object_new (TRACKER_TYPE_MONITOR_FANOTIFY, NULL);
	g_autoptr (GFile) file = g_file_new_for_path ("/test/child");
	struct fanotify_event_metadata event = {
		.vers = FANOTIFY_METADATA_VERSION,
		.event_len = sizeof event,
		.metadata_len = sizeof event,
		.mask = FAN_Q_OVERFLOW,
		.fd = FAN_NOFD,
	};
	Counts counts = { 0 };
	int fds[2];

	g_signal_connect (monitor, "item-deleted", G_CALLBACK (deleted), &counts);
	g_signal_connect (monitor, "events-lost", G_CALLBACK (lost), &counts);
	g_assert_cmpint (pipe (fds), ==, 0);
	monitor->fanotify_fd = fds[0];

	handle_monitor_events (monitor, file, FAN_MOVED_FROM);
	g_assert_nonnull (monitor->moved_file);
	g_assert_cmpint (write (fds[1], &event, sizeof event), ==, sizeof event);
	g_assert_true (fanotify_events_cb (fds[0], G_IO_IN, monitor));
	g_assert_cmpuint (counts.lost, ==, 1);
	g_assert_cmpuint (counts.files, ==, 0);

	/* A short, non-overflow record has no FID either. */
	event.mask = FAN_DELETE;
	g_assert_cmpint (write (fds[1], &event, sizeof event), ==, sizeof event);
	g_assert_true (fanotify_events_cb (fds[0], G_IO_IN, monitor));
	g_assert_cmpuint (counts.lost, ==, 1);
	g_assert_cmpuint (counts.files, ==, 0);

	handle_monitor_events (monitor, file, FAN_DELETE);
	g_assert_cmpuint (counts.files, ==, 1);
	close (fds[1]);
	close (fds[0]);
}

int
main (int argc, char **argv)
{
	g_test_init (&argc, &argv, NULL);
	g_test_add_func ("/monitor/delete", test_delete);
	g_test_add_func ("/monitor/overflow", test_overflow);
	return g_test_run ();
}
