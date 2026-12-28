// inputState(fd) takes the file descriptor of the master side of a PTY, which is `fd` of a terminal of node-pty.
// It returns { unread, noEcho }, or throws an Error when the system refuses, for example when the terminal is gone:
//   unread: bytes of input that no program has read. In canonical mode only complete lines count. 0 is exact. On Linux, a number above 0 can leave out the newest input for a moment.
//   noEcho: the terminal is in canonical mode without echo, as for a password.
// Do not call it after the terminal has closed, because the system gives the number of the file descriptor to other files.
exports.inputState = require('./build/Release/pty_input.node').inputState;
