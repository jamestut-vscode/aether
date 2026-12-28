/* What a terminal does with its input. See index.js for the interface. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <node_api.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

#ifdef __linux__
/* The master only knows its own unread output, so this has to ask the slave.
 * It is open only during the call: the master sees the end of the shell when nobody has the slave open anymore. */
static int unread_input(int master, int *unread) {
	int flags = O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC;
	/* Since Linux 4.13. It needs no path, which could be another terminal's in a container. */
	int slave = ioctl(master, TIOCGPTPEER, flags);
	if (slave < 0) {
		char path[64];
		int error = ptsname_r(master, path, sizeof path);
		if (error) {
			errno = error;
			return -1;
		}
		slave = open(path, flags);
		if (slave < 0) { return -1; }
	}
	/* Input gets from the master to the slave in a work queue of the kernel. When the slave has no input yet, poll() waits for that work, also without a timeout. */
	struct pollfd input = { .fd = slave, .events = POLLIN };
	poll(&input, 1, 0);
	int result = ioctl(slave, FIONREAD, unread), error = errno;
	close(slave);
	errno = error;
	return result;
}
#else
/* On macOS the master has the answer. Opening the slave would be wrong: its last close() waits until all output is read, up to 0.6 seconds. */
static int unread_input(int master, int *unread) {
	return ioctl(master, FIONREAD, unread);
}
#endif

static napi_value fail(napi_env env, const char *what) {
	char message[200];
	snprintf(message, sizeof message, "cannot read the state of the terminal: %s", what);
	napi_throw_error(env, NULL, message);
	return NULL;
}

static napi_value input_state(napi_env env, napi_callback_info info) {
	size_t count = 1;
	napi_value argument, result, value;
	int32_t master;
	if (napi_get_cb_info(env, info, &count, &argument, NULL, NULL) != napi_ok
		|| napi_get_value_int32(env, argument, &master) != napi_ok) {
		return fail(env, "the file descriptor is not a number");
	}
	int unread = 0;
	struct termios mode;
	/* The mode comes last, so that it is not older than the number. The master has the mode of the slave on both systems. */
	if (unread_input(master, &unread) || tcgetattr(master, &mode)) {
		return fail(env, strerror(errno));
	}
	if (napi_create_object(env, &result) != napi_ok
		|| napi_create_int32(env, unread, &value) != napi_ok
		|| napi_set_named_property(env, result, "unread", value) != napi_ok
		|| napi_get_boolean(env, (mode.c_lflag & ICANON) && !(mode.c_lflag & ECHO), &value) != napi_ok
		|| napi_set_named_property(env, result, "noEcho", value) != napi_ok) {
		return fail(env, "no memory");
	}
	return result;
}

NAPI_MODULE_INIT() {
	napi_value function;
	if (napi_create_function(env, "inputState", NAPI_AUTO_LENGTH, input_state, NULL, &function) != napi_ok
		|| napi_set_named_property(env, exports, "inputState", function) != napi_ok) {
		return NULL;
	}
	return exports;
}
